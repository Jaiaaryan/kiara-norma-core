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

    def connect(self) -> dict[str, list[float]]:
        """Verify both buses before enabling torque, using each servo's current position as its first goal."""
        self.err = None
        try:
            import scservo_sdk as scs  # feetech-servo-sdk
        except ImportError as e:
            self.err = "Feetech SDK missing. Run uv sync --extra hardware."
            raise RuntimeError(self.err) from e

        measured: dict[str, list[int]] = {}
        arm_name = "servo bus"
        try:
            for arm in self.cfg["arms"]:
                arm_name = arm["name"]
                hw = arm["hardware"]
                ids = hw["servo_ids"]
                if len(ids) != 7 or len(set(ids)) != 7:
                    raise RuntimeError("expected seven distinct joint servo IDs")
                packet = scs.PacketHandler(0)
                port = scs.PortHandler(hw["port"])
                self.ports[arm_name] = (port, packet)
                if not port.openPort() or not port.setBaudRate(hw.get("baud", 1_000_000)):
                    raise RuntimeError(f"cannot open {hw['port']}")
                self.writers[arm_name] = scs.GroupSyncWrite(port, packet, ADDR_GOAL_POSITION, 2)
                measured[arm_name] = []
                for sid in ids:
                    ticks, result, error = packet.read2ByteTxRx(port, sid, ADDR_PRESENT_POSITION)
                    if result != scs.COMM_SUCCESS or error or not 0 <= ticks <= 4095:
                        raise RuntimeError(f"servo {sid} position read failed (communication {result}, device {error})")
                    measured[arm_name].append(ticks)

            positions = {arm: [self._angle(arm, j, tick) for j, tick in enumerate(ticks)] for arm, ticks in measured.items()}
            for arm in self.cfg["arms"]:
                arm_name = arm["name"]
                port, packet = self.ports[arm_name]
                for sid, ticks in zip(arm["hardware"]["servo_ids"], measured[arm_name]):
                    result, error = packet.write2ByteTxRx(port, sid, ADDR_GOAL_POSITION, ticks)
                    if result != scs.COMM_SUCCESS or error:
                        raise RuntimeError(f"servo {sid} rejected its initial hold position (communication {result}, device {error})")

            for arm in self.cfg["arms"]:
                arm_name = arm["name"]
                port, packet = self.ports[arm_name]
                for sid in arm["hardware"]["servo_ids"]:
                    result, error = packet.write1ByteTxRx(port, sid, ADDR_TORQUE_ENABLE, 1)
                    if result != scs.COMM_SUCCESS or error:
                        raise RuntimeError(f"servo {sid} torque enable failed (communication {result}, device {error})")
        except Exception as e:
            self.disconnect()
            self.err = f"{arm_name}: {e}"
            raise RuntimeError(self.err) from e

        self.connected = True
        return positions

    def disconnect(self):
        for port, _ in self.ports.values():
            try:
                port.closePort()
            except Exception:  # noqa: BLE001
                pass
        self.ports.clear()
        self.writers.clear()
        self.connected = False

    def _calibration(self, arm: str, j: int) -> dict:
        return self.calib.get(arm, {}).get(j, {"center": 2048, "sign": 1})

    def _angle(self, arm: str, j: int, ticks: int) -> float:
        c = self._calibration(arm, j)
        return c["sign"] * (ticks - c["center"]) / TICKS_PER_RAD

    def _ticks(self, arm: str, j: int, q: float) -> int:
        c = self._calibration(arm, j)
        return max(0, min(4095, round(c["center"] + c["sign"] * q * TICKS_PER_RAD)))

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
