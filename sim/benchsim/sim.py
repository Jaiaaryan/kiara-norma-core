"""The live digital twin: MuJoCo physics thread + arm controllers + electrical state.

Sim mode:  trajectories drive MuJoCo position actuators; contacts/electrics come from physics.
Real mode: the same trajectories are streamed to the Feetech servos (hardware.py); the twin mirrors
           the commanded (or read-back) joint positions; instruments are read via SCPI if configured.
"""
from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import dataclass, field

import mujoco
import numpy as np

from . import electrical
from .dut import Dut
from .kinematics import Planning
from .scene import ARM_JOINTS, DEFAULT_BENCH, compile_scene, load_bench, set_home
from .trajectory import JointTrajectory


@dataclass
class Guard:
    """Guarded move: stop `press_time` after the probe's contact switch trips (sprung collet compressed)."""
    arm: str
    press_time: float
    triggered_at: float | None = None


@dataclass
class ArmController:
    name: str
    qadr: np.ndarray
    dadr: np.ndarray
    act: np.ndarray
    hold: np.ndarray
    traj: JointTrajectory | None = None
    tau: float = 0.0                 # trajectory time (advances with dt * override)
    end_tau: float | None = None
    guard: Guard | None = None
    done: threading.Event = field(default_factory=threading.Event)
    busy: str = ""                   # current skill label

    def command(self) -> np.ndarray:
        if self.traj is None:
            return self.hold
        return self.traj.sample(self.tau)


class Simulator:
    def __init__(self, cfg: dict | None = None, bench: str | None = None):
        self.cfg = cfg or load_bench(bench or os.environ.get("BENCH") or DEFAULT_BENCH)
        self.lock = threading.RLock()
        self.plan_lock = threading.Lock()
        self.mode = "sim"
        self.presentation_viewers = 0
        self.camera_source = "twin"   # overview camera: "twin" (rendered) | "real" (top cam drives the twin, topcam.py)
        self.override = 0.6
        self.estop = False
        self.dmm = electrical.Dmm(self._dmm_style())
        self.scope = electrical.Scope()
        self.dut = Dut()
        self.ground_fault: dict | None = None
        self.scene_version = 0
        self.running = False
        self.hw = None  # hardware bridge (real mode)
        self.events: list[dict] = []
        self.ghost: dict[str, np.ndarray] = {}   # arm -> end pose of the motion it is running (shown as a shadow)
        self.load()

    # ------------------------------------------------------------------ setup
    def _dmm_style(self) -> str:
        return "ex330" if self.cfg["instruments"].get("dmm", {}).get("kind") == "handheld_dmm" else "bench"

    @property
    def has_scope(self) -> bool:
        return "scope" in self.cfg["instruments"]

    def load_bench(self, bench_id: str):
        """Swap the whole bench profile (sim/config/<file>.yaml with bench.id == bench_id). Arms come up at home."""
        cfg = load_bench(bench_id)
        with self.lock:
            self.cfg = cfg
            mode = self.dmm.mode
            self.dmm = electrical.Dmm(self._dmm_style())
            self.dmm.mode = mode
            self.scope = electrical.Scope()
            self.ground_fault = None
            self.load()
        self.log("scene", f"bench -> {bench_id}")

    def load(self, board_id: str | None = None, offset: list[float] | None = None, yaw_deg: float | None = None):
        with self.lock:
            if board_id or offset is not None or yaw_deg is not None:
                b = dict(self.cfg["board"])
                if board_id:
                    b["id"] = board_id
                if offset is not None:
                    b["offset"] = offset
                if yaw_deg is not None:
                    b["yaw_deg"] = yaw_deg
                self.cfg = {**self.cfg, "board": b}
            sb, model = compile_scene(self.cfg)
            self.sb, self.model = sb, model
            self.meta = sb.meta
            self.board = sb.board
            self.data = mujoco.MjData(model)
            set_home(model, self.data, self.cfg)
            mujoco.mj_forward(model, self.data)
            m = model
            self.ctrl: dict[str, ArmController] = {}
            for a in sb.arm_names:
                jids = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{a}/{j}") for j in ARM_JOINTS]
                acts = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, f"{a}/act{i + 1}") for i in range(7)]
                qadr = np.array([m.jnt_qposadr[j] for j in jids])
                c = ArmController(a, qadr, np.array([m.jnt_dofadr[j] for j in jids]), np.array(acts),
                                  self.data.qpos[qadr].copy())
                c.done.set()
                self.ctrl[a] = c
            self.tip_geom = {a: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, f"{a}/probe_tip") for a in sb.arm_names}
            self.slide_qadr = {a: int(m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{a}/probe_slide")])
                               for a in sb.arm_names}
            self.tcp_site = {a: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, f"{a}/tcp") for a in sb.arm_names}
            self.needle_site = {a: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, f"{a}/needle") for a in sb.arm_names}
            self.bite_site = {a: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, f"{a}/bite_anchor") for a in sb.arm_names}
            self.bite_eq = {a: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_EQUALITY, f"{a}/bite") for a in sb.arm_names}
            self.pad_geoms = {}
            for g in range(m.ngeom):
                n = m.geom(g).name
                if n.startswith("pad:"):
                    pid = n[4:]
                    pad = next(p for p in self.board["pads"] if p["id"] == pid)
                    self.pad_geoms[g] = pad
            self.pad_sites = []   # (site id, pad) - electrical contact is judged by where the needle point is
            for i in range(m.nsite):
                n = m.site(i).name
                if n.startswith("padsite:"):
                    self.pad_sites.append((i, next(p for p in self.board["pads"] if p["id"] == n[8:])))
            self.cable_geoms = np.array([g for g in range(m.ngeom) if m.geom_contype[g] == 4])
            self.cable_set = set(int(g) for g in self.cable_geoms)
            self.arm_geoms = {a: np.array([g for g in range(m.ngeom) if m.geom(g).name.startswith(f"{a}/")
                                           and m.geom_contype[g] == 2]) for a in sb.arm_names}
            self.env_geoms = np.array([g for g in range(m.ngeom) if m.geom_contype[g] == 1])
            self.tool_of = {a["name"]: self.cfg["tools"][a["tool"]] for a in self.cfg["arms"]}
            self.role_arm = {t["role"]: a for a, t in self.tool_of.items()}   # signal -> leader, reference -> follower
            # settle cables
            for _ in range(300):
                mujoco.mj_step(m, self.data)
            # zero the contact sensors with the probes hanging free (like taring the hall sensor at power-up)
            self.slide_rest = {a: float(self.data.qpos[q]) for a, q in self.slide_qadr.items()}
            self._switch: dict[str, bool] = {}
            self.sim_time0 = self.data.time
            self.dut.load(self.board.get("dut"), self.data.time)   # power-on: the program starts from the top
            mot = self.cfg["motion"]
            self.planning = Planning(sb.xml, sb.arm_names, safety_margin=mot["safety_margin"], use_board_geometry=False)
            self.set_keepout_from_board()
            self.scene_version += 1
            self.log("scene", f"loaded board {self.board['id']}")

    def set_keepout_from_board(self, rect: dict | None = None):
        """Planning keep-out box over the PCB. rect (from vision): {cx, cy, w, h, yaw_deg} in world metres."""
        bm = self.meta["board"]
        top = bm["top_z"]
        kh = self.cfg["motion"]["keepout_height"]
        if rect is None:
            cx, cy = bm["pose"]["pos"][:2]
            w, h = bm["size"][0] / 1000, bm["size"][1] / 1000
            yaw = bm["pose"]["yaw_deg"]
        else:
            cx, cy, w, h, yaw = rect["cx"], rect["cy"], rect["w"], rect["h"], rect.get("yaw_deg", 0.0)
        with self.plan_lock:
            self.planning.set_keepout(np.array([cx, cy, top + kh / 2]), np.array([w / 2 + 0.002, h / 2 + 0.002, kh / 2]), yaw)
            pcb = self.meta["pcb_body"]
            mid = self.planning.model.body_mocapid[pcb]
            self.planning.data.mocap_pos[mid] = bm["pose"]["pos"]
            h = math.radians(bm["pose"]["yaw_deg"]) / 2
            self.planning.data.mocap_quat[mid] = [math.cos(h), 0, 0, math.sin(h)]
        self.keepout = {"center": [cx, cy, top + kh / 2], "size": [w + 0.004, h + 0.004, kh], "yaw_deg": yaw}

    def nudge_board(self, direction: int) -> bool:
        """Slide the whole stack along fixture Y while the probes are clear."""
        with self.lock:
            if self.mode != "sim":
                raise RuntimeError("Board nudging is only available in simulation")
            if self.camera_source == "real":
                raise RuntimeError("The real top camera places the board - switch the camera to Twin to nudge it")
            if any(c.traj is not None or self.data.eq_active[self.bite_eq[a]] or self.probe_switch(a)
                   for a, c in self.ctrl.items()):
                raise RuntimeError("Lift and park the probes before moving the board")
            fx = self.meta["fixture"]
            board = self.meta["board"]
            x, y, z = board["pose"]["pos"]
            angle = math.radians(fx["yaw_deg"])
            axis = np.array([-math.sin(angle), math.cos(angle)])
            old_y = np.dot(np.array([x, y]) - fx["pos"][:2], axis)
            cfg = self.cfg["board"]
            limit = cfg.get("nudge_limit", 0.012)
            center = cfg["offset"][1]
            new_y = np.clip(old_y + direction * cfg.get("nudge_step", 0.003), center - limit, center + limit)
            delta = new_y - old_y
            if abs(delta) < 1e-8:
                return False
            xy = np.array([x, y]) + axis * delta
            pos = [*xy.tolist(), z]
            self.data.mocap_pos[self.model.body_mocapid[self.meta["pcb_body"]]] = pos
            mujoco.mj_forward(self.model, self.data)
            board["pose"] = {**board["pose"], "pos": pos}
            board["nudged"] = True
            self.set_keepout_from_board()
            self.scene_version += 1
            self.log("scene", f"board position moved {delta * 1000:+.0f} mm")
            return True

    def place_board(self, cx_mm: float, cy_mm: float) -> bool:
        """Alt+click push / pull: put the board centre at (cx, cy) in the fixture frame, keeping its yaw (sim only)."""
        with self.lock:
            if self.mode != "sim":
                raise RuntimeError("Moving the board is only available in simulation")
            if self.camera_source == "real":
                raise RuntimeError("The real top camera places the board - switch the camera to Twin to move it")
            if any(c.traj is not None or self.data.eq_active[self.bite_eq[a]] or self.probe_switch(a)
                   for a, c in self.ctrl.items()):
                raise RuntimeError("Lift and park the probes before moving the board")
            fx = self.meta["fixture"]
            # keep the board on the plate: centre within the fixture minus half the board footprint (+5 mm margin)
            bw, bh = (self.meta["board"]["size"][0] / 2000, self.meta["board"]["size"][1] / 2000)
            mx, my = max(0.0, fx["size"][0] / 2 - bw + 0.005), max(0.0, fx["size"][1] / 2 - bh + 0.005)
            cx = float(np.clip(cx_mm / 1000, -mx, mx)) * 1000
            cy = float(np.clip(cy_mm / 1000, -my, my)) * 1000
            yaw = self.meta["board"]["pose"]["yaw_deg"] - fx["yaw_deg"]
            moved = self.set_board_pose_fixture(cx, cy, yaw, 0.05, 0.05)  # RLock: re-entrant
            if moved:
                self.meta["board"].pop("tracked", None)
                self.meta["board"]["nudged"] = True
                self.scene_version += 1
                self.log("scene", f"board placed at ({cx:.0f}, {cy:.0f}) mm fixture")
            return moved

    def reset_board_pose(self) -> bool:
        """Back to the configured placement (bench yaml board.offset / yaw), e.g. when leaving camera-driven mode."""
        b = self.cfg["board"]
        ok = self.set_board_pose_fixture(b["offset"][0] * 1000, b["offset"][1] * 1000, b.get("yaw_deg", 0), 0, 0)
        self.meta["board"].pop("tracked", None)
        return ok

    def set_board_pose_fixture(self, cx_mm: float, cy_mm: float, yaw_deg: float, deadband_mm: float = 0.25,
                               deadband_deg: float = 0.3) -> bool:
        """Live board pose from the top camera (fixture frame: centre mm, yaw deg) -> PCB mocap body. Works in sim
        and real mode; holds still while a probe touches the board (teleporting under a pinned needle explodes)."""
        with self.lock:
            fx = self.meta["fixture"]
            board = self.meta["board"]
            a = math.radians(fx["yaw_deg"])
            x, y = cx_mm / 1000, cy_mm / 1000
            pos = [fx["pos"][0] + x * math.cos(a) - y * math.sin(a), fx["pos"][1] + x * math.sin(a) + y * math.cos(a),
                   board["pose"]["pos"][2]]
            yaw = fx["yaw_deg"] + yaw_deg
            old = board["pose"]
            dyaw = (yaw - old["yaw_deg"] + 180) % 360 - 180
            if math.hypot(pos[0] - old["pos"][0], pos[1] - old["pos"][1]) * 1000 < deadband_mm and abs(dyaw) < deadband_deg:
                return False
            if any(self.data.eq_active[self.bite_eq[a_]] or self.probe_switch(a_) for a_ in self.ctrl):
                return False
            mid = self.model.body_mocapid[self.meta["pcb_body"]]
            h = math.radians(yaw) / 2
            self.data.mocap_pos[mid] = pos
            self.data.mocap_quat[mid] = [math.cos(h), 0, 0, math.sin(h)]
            mujoco.mj_forward(self.model, self.data)
            board["pose"] = {"pos": pos, "yaw_deg": yaw}
            board["tracked"] = True
            self.set_keepout_from_board()
            return True

    def log(self, kind: str, msg: str, **kw):
        e = {"t": time.time(), "kind": kind, "msg": msg, **kw}
        self.events.append(e)
        self.events = self.events[-200:]

    # ------------------------------------------------------------------ physics loop
    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True, name="physics")
        self.thread.start()

    def stop(self):
        self.running = False

    def _loop(self):
        dt = self.model.opt.timestep
        last = time.perf_counter()
        acc = 0.0
        while self.running:
            now = time.perf_counter()
            speed = self.cfg["sim"].get("presentation_speed", 1) if self.presentation_viewers and self.mode == "sim" else 1
            acc += (now - last) * speed
            last = now
            n = min(int(acc / dt), 40)
            if n > 0:
                acc -= n * dt
                with self.lock:
                    dt = self.model.opt.timestep
                    for _ in range(n):
                        self._step(dt)
                if acc > 0.2:  # can't keep up -> drop time instead of spiralling
                    acc = 0.0
            if self.mode == "real" and self.hw is not None:
                self._hw_sync()
            time.sleep(0.001)

    def _step(self, dt: float):
        d, m = self.data, self.model
        speed = 0.0 if self.estop else self.override
        for c in self.ctrl.values():
            if c.traj is not None:
                c.tau += dt * speed
                end = c.end_tau if c.end_tau is not None else c.traj.duration
                if c.guard is not None and c.guard.triggered_at is None and self.probe_switch(c.name):
                    c.guard.triggered_at = c.tau
                    c.end_tau = min(c.traj.duration, c.tau + c.guard.press_time)
                    end = c.end_tau
                if c.tau >= end:
                    c.hold = c.traj.sample(end).copy()
                    c.traj = None
                    c.end_tau = None
                    c.done.set()
            q = c.command()
            if self.mode == "real":
                d.qpos[c.qadr] = q          # twin mirrors the commanded pose kinematically
                d.qvel[c.dadr] = 0
            d.ctrl[c.act] = q
        mujoco.mj_step(m, d)
        self._bite()

    def _bite(self):
        """Pin the needle point while the switch is on and the tip touches something; release when it opens."""
        d = self.data
        for a, e in self.bite_eq.items():
            on = self.probe_switch(a)
            if d.eq_active[e]:
                if not on:
                    d.eq_active[e] = 0
            elif on and self._tip_touching(a):
                self.model.site_pos[self.bite_site[a]] = d.site_xpos[self.needle_site[a]]
                d.eq_active[e] = 1

    def _tip_touching(self, arm: str) -> bool:
        d, tip = self.data, self.tip_geom[arm]
        for i in range(d.ncon):
            g1, g2 = d.contact.geom1[i], d.contact.geom2[i]
            if (g1 == tip or g2 == tip) and (g2 if g1 == tip else g1) not in self.cable_set:
                return True
        return False

    # ------------------------------------------------------------------ probe contact sensing
    def probe_compression(self, arm: str) -> float:
        return float(self.data.qpos[self.slide_qadr[arm]]) - self.slide_rest[arm]

    def probe_switch(self, arm: str) -> bool:
        """Hall switch with hysteresis: operates at switch_at, releases below 40 % of it."""
        comp = self.cfg["gripper"]["compliance"]
        x = self.probe_compression(arm)
        on = self._switch.get(arm, False)
        on = x >= comp["switch_at"] if not on else x >= 0.4 * comp["switch_at"]
        self._switch[arm] = on
        return on

    def probe_state(self, arm: str) -> dict:
        comp = self.cfg["gripper"]["compliance"]
        x = max(0.0, self.probe_compression(arm))
        force = comp["preload_n"] + comp["rate_n_per_mm"] * x * 1000 if x > 5e-5 else 0.0
        return {"compression_mm": round(x * 1000, 2), "force_n": round(force, 2), "switch": self.probe_switch(arm),
                "role": self.tool_of[arm]["role"]}

    # ------------------------------------------------------------------ control API (thread-safe)
    def arm_q(self, arm: str) -> np.ndarray:
        with self.lock:
            c = self.ctrl[arm]
            return c.command().copy()

    def all_q(self) -> dict[str, np.ndarray]:
        with self.lock:
            return {a: c.command().copy() for a, c in self.ctrl.items()}

    def execute(self, arm: str, traj: JointTrajectory, guard: Guard | None = None, label: str = "") -> ArmController:
        with self.lock:
            c = self.ctrl[arm]
            # start from the current command to avoid jumps
            cur = c.command()
            if np.max(np.abs(traj.q[0] - cur)) > 0.02:
                self.log("warn", f"{arm}: trajectory start differs from current pose by "
                                 f"{np.max(np.abs(traj.q[0] - cur)):.3f} rad")
            c.traj = traj
            self.ghost[arm] = np.asarray(traj.q[-1], dtype=float).copy()
            c.tau = 0.0
            c.end_tau = None
            c.guard = guard
            c.busy = label
            c.done.clear()
            return c

    def halt(self, arm: str | None = None):
        if self.hw is not None and hasattr(self.hw, "stop"):   # pin pipeline: stop its own running move
            self.hw.stop()
        self.clear_ghost(arm)
        with self.lock:
            for c in self.ctrl.values():
                if arm and c.name != arm:
                    continue
                c.hold = c.command().copy()
                c.traj = None
                c.end_tau = None
                c.done.set()

    def wait(self, arm: str, timeout: float = 60.0) -> bool:
        return self.ctrl[arm].done.wait(timeout)

    def set_mode(self, mode: str):
        if mode not in ("sim", "real"):
            raise ValueError(mode)
        with self.lock:
            if mode == self.mode:
                return
            if mode == "real":
                if self.estop or any(c.traj is not None for c in self.ctrl.values()):
                    raise RuntimeError("release the E-stop and wait for motion to stop before connecting the real bench")
                self.hw = self._make_bridge()
                positions = self.hw.connect()
                for arm, q in positions.items():
                    c = self.ctrl[arm]
                    c.hold = np.asarray(q)
                    self.data.qpos[c.qadr] = q
                    self.data.qvel[c.dadr] = 0
                    self.data.ctrl[c.act] = q
                mujoco.mj_forward(self.model, self.data)
                twin_only = [a for a in self.ctrl if a not in positions]
                if twin_only:
                    self.log("warn", f"real mode: {', '.join(twin_only)} not connected (no hardware.bus) - twin only")
            elif self.hw is not None:
                self.mode = "sim"
                self.hw.disconnect()
            self.mode = mode
            self.log("mode", f"mode -> {mode}")

    def _make_bridge(self):
        """real.driver: station (NormaCore Station, calibrated in its web UI; default) | feetech (direct serial)."""
        driver = (self.cfg.get("real") or {}).get("driver", "station")
        if driver == "pinpipe":   # our own vision + IK + servo control (sim/pinpipe); the twin only mirrors
            from .pinpipe_bridge import PinPipeBridge
            return PinPipeBridge(self.cfg, self)
        if driver == "feetech":
            from .hardware import HardwareBridge
            return HardwareBridge(self.cfg)
        from .station import StationBridge
        limits = {a: (self.planning.arms[a].lo, self.planning.arms[a].hi) for a in self.ctrl}
        return StationBridge(self.cfg, limits)

    def driven(self, arm: str) -> bool:
        """The arm is a physical arm in real mode (vs twin-only)."""
        return self.mode == "real" and self.hw is not None and arm in getattr(self.hw, "links", {arm: None})

    def arm_live(self, arm: str) -> bool:
        """Commands reach this arm: sim mode, a twin-only arm, or a real arm with torque on."""
        if not self.driven(arm):
            return True
        return getattr(self.hw, "torque_on", lambda a: True)(arm)

    def set_torque(self, arm: str, enabled: bool):
        """Real arm torque. Off: the arm goes limp (hand-guiding) and the twin follows the measured joints."""
        if not self.driven(arm) or not hasattr(self.hw, "set_torque"):
            raise RuntimeError(f"{arm}: not a connected Station arm")
        self.halt(arm)
        self.hw.set_torque(arm, enabled)
        meas = self.hw.measured().get(arm)
        if meas is not None:
            with self.lock:
                self.ctrl[arm].hold = np.asarray(meas)
        self.log("hardware", f"{arm}: torque {'on' if enabled else 'OFF (limp, twin follows the arm)'}")

    def sync_from_real(self, arm: str | None = None):
        """Twin hold = measured joints (after the real arm was moved by hand or stopped short)."""
        meas = self.hw.measured() if self.mode == "real" and self.hw is not None and hasattr(self.hw, "measured") else {}
        with self.lock:
            for a, q in meas.items():
                if (arm is None or a == arm) and self.ctrl[a].traj is None:
                    self.ctrl[a].hold = np.asarray(q)
        return list(meas)

    def apply_holder_offset(self):
        """Re-read the probe-holder mount offset (sim/config/holder_<bench>.json) and rebuild the scene."""
        self.apply_arm_calibration(keys=("gripper",))
        self.log("scene", f"probe holder mount offset {self.cfg['gripper'].get('mount_offset_deg', 0)} deg")

    def apply_arm_calibration(self, keys=("arms",)):
        """Re-read the taught arm poses (sim/config/armcal_<bench>.json) and rebuild the scene; joints stay put."""
        fresh = load_bench(self.cfg["bench"]["id"])
        with self.lock:
            if any(c.traj is not None for c in self.ctrl.values()):
                raise RuntimeError("wait for motion to stop")
            qs = {a: c.command().copy() for a, c in self.ctrl.items()}
            self.cfg = {**self.cfg, **{k: fresh[k] for k in keys}}
            self.load()
            for a, q in qs.items():
                c = self.ctrl[a]
                c.hold = q
                self.data.qpos[c.qadr] = q
                self.data.qvel[c.dadr] = 0
                self.data.ctrl[c.act] = q
            mujoco.mj_forward(self.model, self.data)
        for a in fresh["arms"]:
            link = getattr(self.hw, "links", {}).get(a["name"]) if self.hw is not None else None
            if hasattr(link, "yaw_scale"):   # Station links; the pin pipeline maps arm -> robot name (str)
                link.yaw_scale = float(a.get("yaw_scale", 1.0))
        self.sync_from_real()
        if "arms" in keys:
            self.log("scene", "arm base poses updated from the taught calibration")

    def _hw_sync(self):
        now = time.perf_counter()
        if now - getattr(self, "_hw_last", 0) < 0.02:
            return
        self._hw_last = now
        try:
            hw = self.hw
            fault = getattr(hw, "fault", None)
            if fault and fault != getattr(self, "_hw_fault_seen", None):
                self._hw_fault_seen = fault
                if any(c.traj is not None for c in self.ctrl.values()):
                    self.halt()
                self.log("error", f"hardware: {fault} - motion halted")
            elif not fault:
                self._hw_fault_seen = None
            if hasattr(hw, "measured"):
                meas = hw.measured()
                with self.lock:
                    for a, q in meas.items():   # limp arm (hand-guided): the twin follows it
                        c = self.ctrl[a]
                        if not hw.torque_on(a) and c.traj is None:
                            c.hold = np.asarray(q)
            hw.send({a: self.arm_q(a) for a in self.ctrl if self.arm_live(a)})
        except Exception as e:  # noqa: BLE001 - keep the loop alive
            self.log("error", f"hardware: {e}")

    # ------------------------------------------------------------------ state
    def tcp(self, arm: str) -> tuple[np.ndarray, np.ndarray]:
        with self.lock:
            s = self.tcp_site[arm]
            return self.data.site_xpos[s].copy(), self.data.site_xmat[s].reshape(3, 3).copy()

    def needle_point(self, arm: str) -> np.ndarray:
        """World position of the needle's point."""
        return self.data.site_xpos[self.needle_site[arm]].copy()

    def tip_contacts(self) -> dict[str, dict]:
        """Which pad (copper) each needle is on right now (sim ground truth): something touches the tip (or the
        collet is compressed) and the needle point is within the pad's copper."""
        out = {}
        d = self.data
        g = d.contact.geom[: d.ncon] if d.ncon else np.zeros((0, 2), int)
        for a, tip in self.tip_geom.items():
            hit = np.where((g[:, 0] == tip) | (g[:, 1] == tip))[0]
            info = {"touching": False, "pad": None, "net": None, "geom": None}
            for i in hit:
                other = int(g[i, 1] if g[i, 0] == tip else g[i, 0])
                if other in self.cable_geoms:
                    continue
                info["touching"] = True
                info["geom"] = self.model.geom(other).name
            if info["touching"] or self.probe_compression(a) > 1e-4:
                info["touching"] = True
                p = self.needle_point(a)
                best = None
                for sid, pad in self.pad_sites:
                    q = d.site_xpos[sid]
                    dxy = float(np.hypot(p[0] - q[0], p[1] - q[1]))
                    if dxy <= pad["r"] / 1000 + 0.00015 and abs(p[2] - q[2]) < 0.0008 and (best is None or dxy < best[0]):
                        best = (dxy, pad)
                if best:
                    info.update(pad=best[1]["id"], net=best[1]["net"], offset_mm=round(best[0] * 1000, 2))
            out[a] = info
        return out

    def measured_signal(self) -> tuple[dict | None, dict]:
        """Signal between the red and the black probe (None = at least one probe not on copper)."""
        contacts = self.tip_contacts()
        nets = self.board["nets"]
        sig_c = contacts.get(self.role_arm.get("signal"), {})
        ref_c = contacts.get(self.role_arm.get("reference"), {})
        sig = self._net(nets.get(sig_c.get("net"))) if sig_c.get("net") else None
        ref = self._net(nets.get(ref_c.get("net"))) if ref_c.get("net") else None
        # scope ground = protective earth: reference on a non-ground net would short that net to earth
        fault = None
        if ref is not None and (self.cfg.get("wiring") or {}).get("reference_must_be_ground") and not _is_ground(ref_c["net"], ref):
            fault = {"net": ref_c["net"], "msg": f"reference probe on {ref_c['net']} - the scope ground (earth) shorts it"}
        if (fault is None) != (self.ground_fault is None):
            self.log("error" if fault else "info", fault["msg"] if fault else "ground fault cleared")
        self.ground_fault = fault
        return electrical.relative(sig, ref), {"signal": sig_c, "reference": ref_c}

    def _net(self, net: dict | None) -> dict | None:
        """Board net -> signal. Nets driven by the program on the board (type dut) are resolved right now."""
        if net is not None and net.get("type") == "dut":
            return self.dut.signal(net, self.data.time)
        return net

    def dmm_state(self) -> dict:
        signal, _ = self.measured_signal()
        return {**self.dmm.reading(signal, self.data.time), "probe_arm": self.role_arm.get("signal")}

    def instrument_state(self) -> dict:
        rel, contacts = self.measured_signal()
        t = self.data.time
        out = {"dmm": {**self.dmm.reading(rel, t), "probe_arm": self.role_arm.get("signal")}}
        if self.has_scope:
            w = self.cfg.get("wiring") or {}
            out["scope"] = {**self.scope.view(rel), "channel": w.get("scope_channel", "CH1"),
                            "probe_arm": self.role_arm.get("signal")}
        return out

    def collisions(self) -> list[dict]:
        """Unexpected arm contacts in the physics sim (anything except the probe tip)."""
        d, m = self.data, self.model
        out = []
        if d.ncon == 0:
            return out
        g = d.contact.geom[: d.ncon]
        dist = d.contact.dist[: d.ncon]
        tips = set(self.tip_geom.values())
        for a, ag in self.arm_geoms.items():
            mask = np.isin(g[:, 0], ag) | np.isin(g[:, 1], ag)
            for i in np.where(mask)[0]:
                g1, g2 = int(g[i, 0]), int(g[i, 1])
                if g1 in tips or g2 in tips or dist[i] > -0.0005 or g1 in self.cable_set or g2 in self.cable_set:
                    continue
                out.append({"arm": a, "a": m.geom(g1).name, "b": m.geom(g2).name, "depth": float(-dist[i])})
        return out[:8]

    def snapshot(self) -> dict:
        with self.lock:
            arms = {}
            contacts = self.tip_contacts()
            for a, c in self.ctrl.items():
                p, R = self.data.site_xpos[self.tcp_site[a]], self.data.site_xmat[self.tcp_site[a]].reshape(3, 3)
                q_meas = self.data.qpos[c.qadr]
                arms[a] = {
                    "q": np.round(q_meas, 4).tolist(), "q_cmd": np.round(c.command(), 4).tolist(),
                    "moving": c.traj is not None, "busy": c.busy if c.traj is not None else "",
                    "tcp": np.round(p, 4).tolist(), "tool_axis": np.round(R[:, 2], 3).tolist(),
                    "tilt_deg": round(math.degrees(math.acos(max(-1, min(1, -R[2, 2])))), 1),
                    "contact": contacts[a], "probe": self.probe_state(a),
                }
            instruments = self.instrument_state()   # updates ground_fault -> evaluate first
            return {
                "type": "state", "t": round(self.data.time, 3), "mode": self.mode, "override": self.override,
                "estop": self.estop, "dmm_mode": self.dmm.mode, "ground_fault": self.ground_fault,
                "arms": arms, "instruments": instruments, "collisions": self.collisions(),
                "bench": self.cfg["bench"]["id"], "dut": self.dut.state(self.data.time),
                "board": {"id": self.board["id"], "pose": self.meta["board"]["pose"]}, "keepout": self.keepout,
                "extra_boards": getattr(self, "extra_boards", []),
                "scene_version": self.scene_version, "events": self.events[-12:], "camera_source": self.camera_source,
                "hardware": self.hw.status() if self.hw else None, "ghost": self.ghost_state(),
            }

    def set_ghost(self, arm: str, q) -> None:
        if arm in self.ctrl:
            self.ghost[arm] = np.asarray(q, dtype=float).copy()

    def clear_ghost(self, arm: str | None = None) -> None:
        if arm is None:
            self.ghost.clear()
        else:
            self.ghost.pop(arm, None)

    def ghost_state(self) -> dict:
        """Body poses of each arm at the end of its current motion: {arm: {bodies, xpos, xquat}} (call under lock)."""
        if not self.ghost:
            return {}
        gd = getattr(self, "_gdata", None)
        if gd is None or gd.qpos.shape != self.data.qpos.shape:
            gd = self._gdata = mujoco.MjData(self.model)
        gd.qpos[:] = self.data.qpos
        gd.mocap_pos[:], gd.mocap_quat[:] = self.data.mocap_pos, self.data.mocap_quat
        for a, q in self.ghost.items():
            gd.qpos[self.ctrl[a].qadr] = q
        mujoco.mj_kinematics(self.model, gd)
        out = {}
        for a in self.ghost:
            ids = [i for i in range(self.model.nbody) if (mujoco.mj_id2name(self.model, mujoco.mjtObj.mjOBJ_BODY, i) or "").startswith(f"{a}/")]
            out[a] = {"bodies": ids, "xpos": np.round(gd.xpos[ids], 5).tolist(), "xquat": np.round(gd.xquat[ids], 5).tolist()}
        return out

    def pose_frame(self) -> bytes:
        """Binary frame: [version, t, nbody] + xpos(nbody*3) + xquat(nbody*4) as float32."""
        with self.lock:
            hdr = np.array([self.scene_version, self.data.time, self.model.nbody], dtype=np.float32)
            return hdr.tobytes() + self.data.xpos.astype(np.float32).tobytes() + self.data.xquat.astype(np.float32).tobytes()


def _is_ground(name: str | None, sig: dict | None) -> bool:
    n = (name or "").upper()
    return n in ("GND", "AGND", "DGND", "PGND", "0V", "VSS") or n.startswith("GND")
