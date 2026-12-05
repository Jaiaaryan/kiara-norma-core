"""Real-robot bridge through NormaCore Station (the servo driver the team calibrated the ElRobots with).

Station owns the Feetech bus and each motor's calibrated arc (Station web UI: Auto Calibrate -> Save). We stream
joint goals from the twin's trajectories into Station's command queue and read the measured motor steps back from
its st3215/inference queue. Angles <-> steps use the same mapping as upstream elrobot-ik (the calibrated arc spread
linearly over the URDF joint range; our MuJoCo arm is the same URDF), so a pose in the twin is the pose of the arm.

Lessons from robot/ (kiara-norma-core, robot/AGENTS.md "Safety rules"):
- releasing a bus from Station's leader->follower mirroring drops torque on the whole bus: we do it once on
  connect, then write goal = present position before torque goes back on, so nothing jumps;
- every motor on the bus (gripper / motor 8 too, if fitted) gets torque, or it hangs limp;
- speed / accel never above 1200 / 60 from our code;
- the base servo may not reach the model's full arc (blocked), so its angle reads too large by `yaw_scale`
  (1.074 on their arm, found by the taught fit). We divide measured base angles by it and multiply commands.

Arms with `hardware.bus` (Station bus serial) are driven; arms without one stay twin-only in real mode.
The Station client is async: it runs in its own thread + event loop. The physics thread only calls the
non-blocking send() / measured(); the stream loop picks up the newest targets at `rate_hz`.
"""
from __future__ import annotations

import asyncio
import os
import threading
import time

import numpy as np

from .normacore.arms import BusSnapshot, role
from .normacore.client import StationClient
from .normacore.commands import accel_command, goal_command, mirroring_stop_command, speed_command, torque_command
from .normacore.registers import STEPS_PER_REV

ARM_MOTORS = (1, 2, 3, 4, 5, 6, 7)
MIN_CALIBRATED_RANGE = 100
MAX_SPEED, MAX_ACCEL = 1200, 60   # robot/AGENTS.md: never above this from our tools
DEFAULTS = {"station_url": "ws://127.0.0.1:8889/api", "speed": 1200, "accel": 60, "rate_hz": 30, "stale_ms": 600}


# ---------------------------------------------------------------- calibrated arc <-> URDF angle (upstream mapper)
def arc_length(rmin: int, rmax: int) -> int:
    return rmax - rmin if rmin <= rmax else (STEPS_PER_REV - rmin) + rmax


def arc_fraction(steps: int, rmin: int, rmax: int) -> float:
    length = arc_length(rmin, rmax)
    if length == 0:
        return 0.0
    off = (steps - rmin) % STEPS_PER_REV
    if off > length:   # just past an end: extrapolate from the nearer end instead of wrapping
        past_max, before_min = off - length, STEPS_PER_REV - off
        return -before_min / length if before_min < past_max else 1.0 + past_max / length
    return off / length


def arc_steps(p: float, rmin: int, rmax: int) -> int:
    p = min(1.0, max(0.0, p))   # never command outside the calibrated arc
    return int(rmin + round(p * arc_length(rmin, rmax))) % STEPS_PER_REV


class ArmLink:
    """One driven arm: its bus, joint limits and the angle <-> step mapping."""

    def __init__(self, name: str, serial: str, lo: np.ndarray, hi: np.ndarray, yaw_scale: float = 1.0):
        self.name, self.serial = name, serial
        self.lo, self.hi = np.asarray(lo, float), np.asarray(hi, float)
        self.yaw_scale = float(yaw_scale or 1.0)
        self.torque = False
        self.last_sent: tuple[int, ...] | None = None
        self.target: np.ndarray | None = None

    def angles(self, bus: BusSnapshot) -> np.ndarray:
        q = []
        for i, mid in enumerate(ARM_MOTORS):
            m = bus.motor(mid)
            p = arc_fraction(m.steps, m.range_min, m.range_max)
            q.append(self.lo[i] + p * (self.hi[i] - self.lo[i]))
        q[0] /= self.yaw_scale
        return np.array(q)

    def steps(self, q: np.ndarray, bus: BusSnapshot) -> dict[int, int]:
        out = {}
        for i, mid in enumerate(ARM_MOTORS):
            m = bus.motor(mid)
            a = float(q[i]) * (self.yaw_scale if i == 0 else 1.0)
            span = self.hi[i] - self.lo[i]
            out[mid] = arc_steps((a - self.lo[i]) / span if span else 0.0, m.range_min, m.range_max)
        return out


def check_bus(bus: BusSnapshot, allow_low_voltage: bool = False) -> str | None:
    """Why this bus can't be driven, or None."""
    missing = [mid for mid in ARM_MOTORS if bus.motor(mid) is None]
    if missing:
        return f"motors {missing} missing on bus {bus.serial}"
    bad = [mid for mid in ARM_MOTORS if not bus.motor(mid).range_frozen
           or arc_length(bus.motor(mid).range_min, bus.motor(mid).range_max) < MIN_CALIBRATED_RANGE]
    if bad:
        return f"bus {bus.serial}: motors {bad} not calibrated in Station (web UI :8889 -> Calibrating Bus -> Auto Calibrate -> Save)"
    errs = [f"{m.id}: {m.error_detail}" for m in bus.motors if m.error]
    if errs:
        return f"bus {bus.serial}: motor errors {errs}"
    if role(bus) != "follower" and not allow_low_voltage:
        return (f"bus {bus.serial} runs at {bus.voltage_v:.1f} V (a 5 V leader arm). Drive 12 V followers only, or set "
                f"hardware.allow_low_voltage: true for this arm")
    return None


class StationBridge:
    driver = "station"

    def __init__(self, cfg: dict, limits: dict[str, tuple[np.ndarray, np.ndarray]]):
        rc = {**DEFAULTS, **(cfg.get("real") or {})}
        self.url = os.environ.get("STATION_URL") or rc["station_url"]
        self.speed = int(min(rc["speed"], MAX_SPEED))
        self.accel = int(min(rc["accel"], MAX_ACCEL))
        self.period = 1.0 / float(rc["rate_hz"])
        self.stale_ms = float(rc["stale_ms"])
        self.cfg = cfg
        self.links: dict[str, ArmLink] = {}
        for a in cfg["arms"]:
            hw = a.get("hardware") or {}
            if hw.get("bus"):
                lo, hi = limits[a["name"]]
                self.links[a["name"]] = ArmLink(a["name"], str(hw["bus"]), lo, hi, a.get("yaw_scale", 1.0))
        self.client: StationClient | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.thread: threading.Thread | None = None
        self.connected = False
        self.err: str | None = None
        self.skipped: dict[str, str] = {}   # configured arms left twin-only at connect (bus missing / not calibrated)
        self.fault: str | None = None   # set by the stream loop (stale state, motor error); sim halts on it
        self.sent = 0
        self._stream_task = None

    # ---------------------------------------------------------------- async plumbing
    def _call(self, coro, timeout: float = 10.0):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def _start_loop(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True, name="station")
        self.thread.start()

    def buses(self) -> list[BusSnapshot]:
        return self.client.buses() if self.client else []

    def bus(self, serial: str) -> BusSnapshot | None:
        return next((b for b in self.buses() if b.serial == serial), None)

    # ---------------------------------------------------------------- lifecycle
    def connect(self) -> dict[str, list[float]]:
        """Check every configured bus, take it over from Station's mirroring and hold it where it is (torque on).
        Returns the measured joint angles of the driven arms."""
        self.err = self.fault = None
        if not self.links:
            self.err = ("no arm has hardware.bus (its Station bus serial) in the bench profile. Station web UI :8889 or "
                        "GET /api/robot/buses lists the serials")
            raise RuntimeError(self.err)
        try:
            self._start_loop()
            return self._call(self._connect(), timeout=15)
        except Exception as e:
            self.err = self.err or str(e)
            self.disconnect()
            raise RuntimeError(self.err) from e

    async def _connect(self) -> dict[str, list[float]]:
        self.client = StationClient(self.url, reconnect_delay_s=0.5)
        await self.client.start()
        if not await self.client.wait_connected(4) or not await self.client.wait_frame(4):
            self.err = (f"no servo state from NormaCore Station at {self.url}. Start it: robot/scripts/run-station.sh "
                        f"(set STATION_URL / real.station_url if it runs elsewhere)")
            raise RuntimeError(self.err)
        positions = {}
        self.skipped = {}
        have = ", ".join(f"{b.serial} ({role(b)}, {b.voltage_v:.1f} V)" for b in self.buses()) or "none"
        claimed = {lk.serial for lk in self.links.values()}
        for name, link in list(self.links.items()):
            if link.serial == "auto":   # hardware.bus: auto -> the one 12 V bus no other arm claims
                free = [b.serial for b in self.buses() if b.serial not in claimed and role(b) == "follower"]
                if len(free) != 1:
                    self.skipped[name] = f"bus auto: {len(free)} unassigned follower buses (buses: {have})"
                    del self.links[name]
                    continue
                link.serial = free[0]
                claimed.add(free[0])
            bus = self.bus(link.serial)
            arm_cfg = next(a for a in self.cfg["arms"] if a["name"] == name)
            why = (f"bus {link.serial} not on the Station (buses: {have})" if bus is None
                   else check_bus(bus, bool((arm_cfg.get("hardware") or {}).get("allow_low_voltage"))))
            if why:   # this arm stays twin-only; the others still connect
                self.skipped[name] = why
                del self.links[name]
                continue
            positions[name] = link.angles(bus).tolist()
        if not self.links:
            self.err = "; ".join(f"{n}: {w}" for n, w in self.skipped.items())
            raise RuntimeError(self.err)
        for link in self.links.values():
            await self._hold(link)
        self.connected = True
        self._stream_task = asyncio.get_running_loop().create_task(self._stream())
        return positions

    async def _hold(self, link: ArmLink):
        """Take the bus over and switch torque on where the arm is now (goal = present steps first: no jump)."""
        bus = self.bus(link.serial)
        ids = [m.id for m in bus.motors]
        await self.client.send_commands([mirroring_stop_command(link.serial)])   # leader must not fight us
        bus = self.bus(link.serial)   # newest reading (the arm may have sagged while the bus switched over)
        present = {m.id: m.steps for m in bus.motors}
        await self.client.send_commands([goal_command(link.serial, present), speed_command(link.serial, ids, self.speed),
                                         accel_command(link.serial, ids, self.accel)])
        await self.client.send_commands([torque_command(link.serial, ids, True)])
        link.last_sent = tuple(present[mid] for mid in ARM_MOTORS)
        link.target = None
        link.torque = True

    def disconnect(self):
        """Stop streaming. Torque stays as it is (releasing it would drop the arms): use set_torque first."""
        self.connected = False
        if self.loop:
            try:
                if self._stream_task:
                    self.loop.call_soon_threadsafe(self._stream_task.cancel)
                if self.client:
                    self._call(self.client.stop(), timeout=3)
            except Exception:  # noqa: BLE001
                pass
            self.loop.call_soon_threadsafe(self.loop.stop)
        self.client = None
        self.loop = None

    # ---------------------------------------------------------------- streaming
    def send(self, qs: dict):
        """Non-blocking: newest joint targets of the driven arms (the stream loop sends them)."""
        for arm, q in qs.items():
            link = self.links.get(arm)
            if link is not None:
                link.target = np.asarray(q, float).copy()

    async def _stream(self):
        while True:
            await asyncio.sleep(self.period)
            fault = None
            try:
                age = self.client.frame_age_ms()
                if not self.client.connected or age is None or age > self.stale_ms:
                    self.fault = f"Station state stale ({'disconnected' if not self.client.connected else f'{age:.0f} ms old'})"
                    continue
                cmds = []
                for link in self.links.values():
                    bus = self.bus(link.serial)
                    if bus is None:
                        fault = f"{link.name}: bus {link.serial} vanished from the Station"
                        continue
                    bad = [f"{m.id}: {m.error_detail}" for m in bus.motors if m.error]
                    if bad:
                        fault = f"{link.name}: motor error {bad}"
                    if not link.torque or link.target is None:
                        continue
                    goals = link.steps(link.target, bus)
                    key = tuple(goals[mid] for mid in ARM_MOTORS)
                    if key != link.last_sent:
                        cmds.append(goal_command(link.serial, goals))
                        link.last_sent = key
                if cmds:
                    await self.client.send_commands(cmds)
                    self.sent += 1
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - keep streaming, report it
                fault = f"Station: {e}"
            self.fault = fault

    # ---------------------------------------------------------------- reads + torque
    def measured(self) -> dict[str, np.ndarray]:
        out = {}
        for name, link in self.links.items():
            bus = self.bus(link.serial)
            if bus is not None and all(bus.motor(mid) for mid in ARM_MOTORS):
                out[name] = link.angles(bus)
        return out

    def torque_on(self, arm: str) -> bool:
        link = self.links.get(arm)
        return bool(link and link.torque)

    def set_torque(self, arm: str, enabled: bool):
        link = self.links.get(arm)
        if link is None:
            raise RuntimeError(f"{arm} is not driven (no hardware.bus)")
        if enabled:
            self._call(self._hold(link))
        else:
            link.torque = False
            link.target = None
            bus = self.bus(link.serial)
            ids = [m.id for m in bus.motors] if bus else list(ARM_MOTORS)
            self._call(self.client.send_commands([torque_command(link.serial, ids, False)]))

    def clear_fault(self):
        self.fault = None

    def status(self) -> dict:
        buses = []
        for b in self.buses():
            driven = next((lk.name for lk in self.links.values() if lk.serial == b.serial), None)
            why = check_bus(b, True) or ""
            buses.append({"serial": b.serial, "role": role(b), "voltage": round(b.voltage_v, 1), "arm": driven,
                          "calibrated": "not calibrated" not in why and "missing" not in why,
                          "torque": all(m.torque_enabled for m in b.motors), "motors": len(b.motors),
                          "errors": [f"{m.id}: {m.error_detail}" for m in b.motors if m.error]})
        meas = self.measured()
        arms = {}
        for name, link in self.links.items():
            q = meas.get(name)
            arms[name] = {"bus": link.serial, "torque": link.torque, "yaw_scale": link.yaw_scale,
                          "q": None if q is None else [round(float(v), 4) for v in q],
                          "lag_deg": None if q is None or link.target is None
                          else round(float(np.degrees(np.max(np.abs(link.target - q)))), 2)}
        age = self.client.frame_age_ms() if self.client else None
        return {"driver": self.driver, "url": self.url, "connected": self.connected, "arms": list(self.links) if self.connected else [],
                "error": self.err, "fault": self.fault,
                "skipped": [f"{n} twin-only: {w}" for n, w in self.skipped.items()], "frame_age_ms": None if age is None else round(age),
                "buses": buses, "arm_state": arms, "speed": self.speed, "accel": self.accel}


async def probe_station(url: str, timeout: float = 3.0) -> dict:
    """One-shot look at a Station (no takeover): which buses / arms it sees. For the settings panel."""
    c = StationClient(url, reconnect_delay_s=0.5)
    await c.start()
    try:
        if not await c.wait_connected(timeout) or not await c.wait_frame(timeout):
            return {"url": url, "reachable": False, "buses": []}
        return {"url": url, "reachable": True, "buses": [
            {"serial": b.serial, "role": role(b), "voltage": round(b.voltage_v, 1), "motors": len(b.motors),
             "problem": check_bus(b, True), "torque": all(m.torque_enabled for m in b.motors)} for b in c.buses()]}
    finally:
        await c.stop()
