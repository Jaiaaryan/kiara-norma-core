"""Real-robot bridge: stream joint targets to Feetech ST3215 bus servos (both ElRobot arms).

Install extras: `uv sync --extra hardware`. Calibration lives in config/calibration.yaml
(per servo: id, center tick, sign). 4096 ticks per revolution, 2048 = mechanical centre.
Hackathon-grade: position-only streaming at 50 Hz with GroupSyncWrite, no torque/current safety beyond
the servo's own limits. Keep a hand on the E-stop.
"""
from __future__ import annotations

import math
from pathlib import Path

import yaml

CALIB = Path(__file__).resolve().parents[1] / "config/calibration.yaml"
ADDR_TORQUE_ENABLE = 40
ADDR_GOAL_POSITION = 42
ADDR_PRESENT_POSITION = 56
TICKS_PER_RAD = 4096 / (2 * math.pi)


class HardwareBridge:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.calib = yaml.safe_load(CALIB.read_text()) if CALIB.exists() else {}
        self.ports: dict[str, object] = {}
        self.writers: dict[str, object] = {}
        self.err: str | None = None
        self.connected = False

    def connect(self):
        try:
            import scservo_sdk as scs  # feetech-servo-sdk
        except ImportError:
            self.err = "feetech-servo-sdk not installed (uv sync --extra hardware) - real mode is mirror-only"
            return
        for arm in self.cfg["arms"]:
            hw = arm.get("hardware", {})
            try:
                port = scs.PortHandler(hw["port"])
                if not port.openPort() or not port.setBaudRate(hw.get("baud", 1_000_000)):
                    raise RuntimeError(f"cannot open {hw['port']}")
                packet = scs.PacketHandler(0)
                sync = scs.GroupSyncWrite(port, packet, ADDR_GOAL_POSITION, 2)
                for sid in hw["servo_ids"]:
                    packet.write1ByteTxRx(port, sid, ADDR_TORQUE_ENABLE, 1)
                self.ports[arm["name"]] = (port, packet)
                self.writers[arm["name"]] = sync
            except Exception as e:  # noqa: BLE001
                self.err = f"{arm['name']}: {e}"
        self.connected = bool(self.ports)

    def disconnect(self):
        for port, _ in self.ports.values():
            try:
                port.closePort()
            except Exception:  # noqa: BLE001
                pass
        self.ports.clear()
        self.writers.clear()
        self.connected = False

    def _ticks(self, arm: str, j: int, q: float) -> int:
        c = self.calib.get(arm, {}).get(j, {"center": 2048, "sign": 1})
        return int(max(0, min(4095, c["center"] + c["sign"] * q * TICKS_PER_RAD)))

    def send(self, qs: dict):
        for arm, q in qs.items():
            sync = self.writers.get(arm)
            if sync is None:
                continue
            ids = next(a["hardware"]["servo_ids"] for a in self.cfg["arms"] if a["name"] == arm)
            sync.clearParam()
            for j, (sid, qj) in enumerate(zip(ids, q)):
                t = self._ticks(arm, j, float(qj))
                sync.addParam(sid, [t & 0xFF, (t >> 8) & 0xFF])
            sync.txPacket()

    def status(self) -> dict:
        return {"connected": self.connected, "arms": list(self.ports), "error": self.err}
