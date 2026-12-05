"""Fake NormaCore Station for testing real mode without the arms (same WebSocket protocol as Station's --web /api).

Serves st3215/inference frames (20 Hz) for one or more ElRobot buses and executes command writes: sync-write of
torque / accel / goal / speed, and the mirroring stop (which drops torque on the whole bus, like the real Station
does, robot/AGENTS.md rule 11). Servos move to their goal at the commanded speed while torque is on.

  cd sim && PYTHONPATH=. uv run python tools/fake_station.py                       # follower bus 5B3E090139 @ 12 V
  PYTHONPATH=. uv run python tools/fake_station.py --bus 5B3E090139:12 --bus LEADER0001:5 --short-base 160
  then: STATION_URL=ws://127.0.0.1:8889/api (default) and switch the app to real mode.
"""
from __future__ import annotations

import argparse
import asyncio
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from websockets.asyncio.server import serve  # noqa: E402
from websockets.exceptions import ConnectionClosed  # noqa: E402

from benchsim.normacore import registers as R  # noqa: E402
from benchsim.normacore.proto import commands_pb2, drivers_pb2, mirroring_pb2, normfs_pb2, st3215_pb2  # noqa: E402

# URDF joint limits (sim/robots/elrobot/elrobot_raw.xml, motors 1..8)
LIMITS = [(-1.5509, 1.5509), (-1.6122, 1.6122), (-1.761, 1.761), (-1.7533, 1.7533), (-2.62, 3.252), (-1.3775, 1.7641),
          (-3.2014, 2.7336), (0.0, 2.2028)]
HOME = [0.0, -1.22, -0.37, 1.40, 0.0, -0.30, 0.05, 1.0]
STEPS_PER_RAD = 4096 / (2 * math.pi)


class Motor:
    def __init__(self, mid: int, volts: float, arc_deg: float | None):
        lo, hi = LIMITS[mid - 1]
        span_steps = (arc_deg if arc_deg else math.degrees(hi - lo)) * 4096 / 360
        self.id = mid
        self.rmin = int(2048 - span_steps / 2)
        self.rmax = int(2048 + span_steps / 2)
        sign = -1 if mid == 8 else 1
        p = (HOME[mid - 1] - lo) / (hi - lo)
        if sign < 0:
            p = 1 - p
        self.pos = float(self.rmin + p * (self.rmax - self.rmin))
        self.goal = int(self.pos)
        self.speed = 600
        self.accel = 30
        self.torque = False
        self.volts = volts

    def step(self, dt: float):
        if not self.torque:
            return
        d = self.goal - self.pos
        v = (self.speed or 3000) * dt
        self.pos += max(-v, min(v, d))

    def snapshot(self) -> bytes:
        b = bytearray(R.SNAPSHOT_SIZE)
        b[R.ADDR_TORQUE_ENABLE] = 1 if self.torque else 0
        b[R.ADDR_ACCEL] = self.accel
        b[R.ADDR_GOAL_POSITION:R.ADDR_GOAL_POSITION + 2] = int(self.goal).to_bytes(2, "little")
        b[R.ADDR_GOAL_SPEED:R.ADDR_GOAL_SPEED + 2] = int(self.speed).to_bytes(2, "little")
        b[R.ADDR_PRESENT_POSITION:R.ADDR_PRESENT_POSITION + 2] = (int(round(self.pos)) % 4096).to_bytes(2, "little")
        b[R.ADDR_PRESENT_VOLTAGE] = int(self.volts * 10)
        return bytes(b)


class FakeStation:
    def __init__(self, buses: list[tuple[str, float]], short_base: float | None, motors: int = 8):
        self.buses = {s: [Motor(i, v, short_base if i == 1 else None) for i in range(1, motors + 1)] for s, v in buses}
        self.writes = 0

    def frame(self) -> bytes:
        st = st3215_pb2.InferenceState()
        for serial, motors in self.buses.items():
            b = st.buses.add()
            b.bus.serial_number = serial
            for m in motors:
                ms = b.motors.add()
                ms.id = m.id
                ms.state = m.snapshot()
                ms.range_min, ms.range_max, ms.range_freezed = m.rmin, m.rmax, True
        return st.SerializeToString()

    def apply(self, pack: bytes):
        p = commands_pb2.StationCommandsPack.FromString(pack)
        for dc in p.commands:
            if dc.type == drivers_pb2.STC_MOTOR_MIRRORING_COMMAND:
                c = mirroring_pb2.Command.FromString(dc.body)
                for m in self.buses.get(c.source.unique_id, []):
                    m.torque = False   # what the real Station does on a mirroring stop
                print(flush=True, *[f"mirroring stop {c.source.unique_id} (torque dropped)"])
            elif dc.type == drivers_pb2.STC_ST3215_COMMAND:
                c = st3215_pb2.Command.FromString(dc.body)
                motors = {m.id: m for m in self.buses.get(c.target_bus_serial, [])}
                if not c.HasField("sync_write"):
                    continue
                addr = c.sync_write.address
                for w in c.sync_write.motors:
                    m = motors.get(w.motor_id)
                    if m is None:
                        continue
                    v = int.from_bytes(w.value, "little")
                    if addr == R.ADDR_TORQUE_ENABLE:
                        m.torque = bool(v)
                        if m.torque:
                            pass
                    elif addr == R.ADDR_GOAL_POSITION:
                        m.goal = v
                    elif addr == R.ADDR_GOAL_SPEED:
                        m.speed = v
                    elif addr == R.ADDR_ACCEL:
                        m.accel = v
                if addr == R.ADDR_TORQUE_ENABLE:
                    print(f"torque {c.target_bus_serial}: {[(w.motor_id, w.value[0]) for w in c.sync_write.motors]}")

    async def physics(self):
        while True:
            await asyncio.sleep(0.01)
            for motors in self.buses.values():
                for m in motors:
                    m.step(0.01)

    async def handler(self, ws):
        follow_id = None

        async def follow():
            while True:
                if follow_id is not None:
                    r = normfs_pb2.ServerResponse()
                    r.read.read_id = follow_id
                    r.read.result = normfs_pb2.ReadResponse.RR_ENTRY
                    r.read.data = self.frame()
                    await ws.send(r.SerializeToString())
                await asyncio.sleep(0.05)

        task = asyncio.create_task(follow())
        try:
            async for raw in ws:
                req = normfs_pb2.ClientRequest.FromString(raw)
                resp = normfs_pb2.ServerResponse()
                if req.HasField("setup"):
                    resp.setup.version = 1
                    resp.setup.instance_id = "fake-station"
                elif req.HasField("write"):
                    for pk in req.write.packets:
                        self.apply(pk)
                    self.writes += 1
                    resp.write.write_id = req.write.write_id
                    resp.write.result = normfs_pb2.WriteResponse.WR_DONE
                elif req.HasField("read"):
                    resp.read.read_id = req.read.read_id
                    if req.read.queue_id == "st3215/inference" and req.read.limit == 0:
                        follow_id = req.read.read_id
                        resp.read.result = normfs_pb2.ReadResponse.RR_START
                    else:
                        resp.read.result = normfs_pb2.ReadResponse.RR_QUEUE_NOT_FOUND
                else:
                    continue
                await ws.send(resp.SerializeToString())
        except ConnectionClosed:
            pass
        finally:
            task.cancel()


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8889)
    ap.add_argument("--bus", action="append", help="SERIAL:VOLTS (default 5B3E090139:12)")
    ap.add_argument("--short-base", type=float, default=None, help="base motor calibrated arc in deg (real arm: 160)")
    ap.add_argument("--motors", type=int, default=8, help="7 = probe holder on motor 7, no gripper servo")
    a = ap.parse_args()
    buses = [(b.split(":")[0], float(b.split(":")[1])) for b in (a.bus or ["5B3E090139:12"])]
    st = FakeStation(buses, a.short_base, a.motors)
    asyncio.create_task(st.physics())
    async with serve(st.handler, a.host, a.port, max_size=16 * 1024 * 1024):
        print(f"fake Station on ws://{a.host}:{a.port}/api with buses {buses}")
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
