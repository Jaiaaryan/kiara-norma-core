"""Real mode through the pin pipeline (sim/pinpipe): our own vision, inverse kinematics and servo control.

`real.driver: pinpipe`. The twin and the agent only give the order ("probe this point with that arm"); the pipeline
finds nothing by itself here, it gets the point in fixture mm (from `/api/pin/locate`, i.e. Claude on the top-camera
photo), converts it to its own table frame, solves its own IK and drives the servos directly over the Feetech bus.
NormaCore Station must NOT hold the buses. The twin does no planning for these arms: it mirrors the measured joints.

Mapping twin arm -> pipeline robot: `arms[].hardware.bus` equals `usb_serial` in sim/pinpipe/robots.json.
Fixture frame <-> pipeline table frame: both are tied to the same ArUco sheets, so the transform is fitted from the
marker centres (fixture.markers vs. sim/pinpipe/table_calibration.json).

Calibration (per machine / rig, see sim/pinpipe/*.py): calibrate_table.py, robot_control.py --robot X calibrate,
calibrate_robot.py --robot X.
"""
from __future__ import annotations

import asyncio
import math
import sys
from pathlib import Path

import numpy as np

PINPIPE = Path(__file__).resolve().parents[1] / "pinpipe"
if str(PINPIPE) not in sys.path:   # flat modules (they also run as stand-alone scripts)
    sys.path.insert(0, str(PINPIPE))

DEFAULTS = {"hover_mm": 20.0, "press_mm": 1.0, "zoom": True}


def _pipeline_modules():
    import pipeline  # noqa: PLC0415 - needs scipy / pyserial, only in real mode
    import robots  # noqa: PLC0415
    return pipeline, robots


def fit_table_to_fixture(table: dict, fixture_cfg: dict) -> tuple[float, np.ndarray, float]:
    """Rotation angle + shift taking pipeline table mm to fixture mm, and the rms residual (mm)."""
    centres = {int(m["id"]): np.array(m["center"][:2], float) * 1000 for m in fixture_cfg.get("markers", [])}
    ids = sorted(i for i in table["markers_mm"] if i in centres)
    if len(ids) < 2:
        raise RuntimeError("pin pipeline: fewer than two ArUco markers are known to both the fixture and "
                           "sim/pinpipe/table_calibration.json")
    a = np.array([np.asarray(table["markers_mm"][i]).mean(axis=0) for i in ids])
    b = np.array([centres[i] for i in ids])
    ac, bc = a - a.mean(axis=0), b - b.mean(axis=0)
    phi = math.atan2(float(np.sum(ac[:, 0] * bc[:, 1] - ac[:, 1] * bc[:, 0])), float(np.sum(ac * bc)))
    c, s = math.cos(phi), math.sin(phi)
    R = np.array([[c, -s], [s, c]])
    shift = b.mean(axis=0) - R @ a.mean(axis=0)
    rms = float(np.sqrt(np.mean(np.sum((a @ R.T + shift - b) ** 2, axis=1))))
    return phi, shift, rms


class PinPipeBridge:
    driver = "pinpipe"
    SKILLS = ("probe", "retract", "home", "reseat", "check_pair")

    def __init__(self, cfg: dict, sim):
        self.cfg, self.sim = cfg, sim
        self.opts = {**DEFAULTS, **(cfg.get("pinpipe") or {})}
        self.pipe = None
        self.links: dict[str, str] = {}     # twin arm -> pipeline robot name
        self.skipped: dict[str, str] = {}
        self.connected = False
        self.err: str | None = None
        self.fault: str | None = None
        self.phi, self.shift, self.fit_rms = 0.0, np.zeros(2), 0.0
        self._estop_seen = False

    # ---------------------------------------------------------------- frames
    def to_table(self, x_mm: float, y_mm: float) -> tuple[float, float]:
        c, s = math.cos(self.phi), math.sin(self.phi)
        dx, dy = x_mm - self.shift[0], y_mm - self.shift[1]
        return c * dx + s * dy, -s * dx + c * dy

    def to_fixture(self, x_mm: float, y_mm: float) -> tuple[float, float]:
        c, s = math.cos(self.phi), math.sin(self.phi)
        return c * x_mm - s * y_mm + self.shift[0], s * x_mm + c * y_mm + self.shift[1]

    def board_top_mm(self) -> float:
        """Board top above the plane the ArUco sheets lie on (the pipeline's table plane = fixture top)."""
        return (self.sim.meta["board"]["top_z"] - self.sim.meta["fixture"]["top_z"]) * 1000

    # ---------------------------------------------------------------- lifecycle
    def connect(self) -> dict[str, list[float]]:
        self.err = self.fault = None
        try:
            pipeline, robots = _pipeline_modules()
            by_serial = {entry["usb_serial"]: name for name, entry in robots.load().items()}
            self.links, self.skipped = {}, {}
            for a in self.cfg["arms"]:
                bus = str((a.get("hardware") or {}).get("bus") or "")
                robot = by_serial.get(bus)
                if robot is None:
                    self.skipped[a["name"]] = f"bus {bus or 'none'} is not in sim/pinpipe/robots.json"
                elif not robots.file_for(robot, "table_to_robot").exists():   # one calibrated arm is enough to start
                    self.skipped[a["name"]] = (f"'{robot}' is not calibrated: run 'python calibrate_robot.py "
                                               f"--robot {robot}' in sim/pinpipe")
                else:
                    self.links[a["name"]] = robot
            if not self.links:
                raise RuntimeError("; ".join(f"{n}: {w}" for n, w in self.skipped.items()) or "no arms configured")
            self.pipe = pipeline.PinPipeline(list(self.links.values()))
            self.phi, self.shift, self.fit_rms = fit_table_to_fixture(self.pipe.table, self.cfg["fixture"])
            if self.fit_rms > 5.0:
                raise RuntimeError(f"pin pipeline: its marker layout and the fixture's differ by {self.fit_rms:.1f} mm rms "
                                   "(sheets moved? re-run sim/pinpipe/calibrate_table.py or the top-camera calibration)")
            angles = self.pipe.connect()
        except Exception as e:
            self.err = str(e)
            self.disconnect()
            raise RuntimeError(self.err) from e
        self.connected = True
        robot_to_arm = {r: a for a, r in self.links.items()}
        return {robot_to_arm[r]: np.asarray(q).tolist() for r, q in angles.items()}

    def disconnect(self):
        """Close the serial ports. Torque stays as it is (releasing it would drop the arms)."""
        self.connected = False
        if self.pipe is not None:
            try:
                self.pipe.close()
            except Exception:  # noqa: BLE001
                pass
        self.pipe = None

    # ---------------------------------------------------------------- twin side
    def send(self, qs: dict):
        """The twin plans nothing for these arms: the pipeline drives them itself."""

    def measured(self) -> dict[str, np.ndarray]:
        if self.pipe is None:
            return {}
        if self.sim.estop and not self._estop_seen:   # E-stop latched: stop a running pipeline move
            self.pipe.stop()
        self._estop_seen = bool(self.sim.estop)
        meas = self.pipe.measured()
        return {arm: meas[robot] for arm, robot in self.links.items() if robot in meas}

    def torque_on(self, arm: str) -> bool:
        """False on purpose: the twin then mirrors the measured joints instead of commanding its own pose."""
        return False

    def stop(self):
        if self.pipe is not None:
            self.pipe.stop()

    def set_torque(self, arm: str, enabled: bool):
        if arm not in self.links:
            raise RuntimeError(f"{arm} is not driven by the pin pipeline")
        self.pipe.set_torque(self.links[arm], enabled)

    def clear_fault(self):
        self.fault = None

    def status(self) -> dict:
        arms = {}
        if self.pipe is not None and self.connected:
            for arm, robot in self.links.items():
                try:
                    q = self.pipe.arms[robot].angles()
                    arms[arm] = {"bus": robot, "torque": self.pipe.torque(robot), "yaw_scale": 1.0,
                                 "q": [round(float(v), 4) for v in q], "lag_deg": None}
                except Exception as e:  # noqa: BLE001
                    arms[arm] = {"bus": robot, "torque": False, "yaw_scale": 1.0, "q": None, "lag_deg": None}
                    self.fault = f"{arm}: {e}"
        return {"driver": self.driver, "url": "sim/pinpipe (direct servo bus)", "connected": self.connected,
                "arms": list(self.links) if self.connected else [], "error": self.err, "fault": self.fault,
                "skipped": [f"{n} twin-only: {w}" for n, w in self.skipped.items()], "frame_age_ms": 0,
                "buses": [], "arm_state": arms, "speed": None, "accel": None,
                "table_fit_rms_mm": round(self.fit_rms, 2)}

    # ---------------------------------------------------------------- vision
    async def locate(self, query: str, height_mm: float) -> dict:
        """Find the described point on the top-camera photo. Returns fixture mm. Arms must be out of the picture."""
        found = await asyncio.to_thread(self.pipe.locate, query, self.board_top_mm() + height_mm, self.opts["zoom"])
        out = {"found": found["found"], "label": found["label"], "confidence": found["confidence"],
               "markers": found["markers"], "x_mm": None, "y_mm": None}
        if found["found"]:
            fx, fy = self.to_fixture(found["x_mm"], found["y_mm"])
            out["x_mm"], out["y_mm"] = round(fx, 2), round(fy, 2)
        return out

    # ---------------------------------------------------------------- skills (same names / results as skills.py)
    def _robot(self, arm: str) -> str:
        if arm not in self.links:
            raise self._error(f"{arm} is not driven by the pin pipeline ({self.skipped.get(arm, 'unknown arm')})")
        return self.links[arm]

    @staticmethod
    def _error(msg: str) -> Exception:
        from .skills import SkillError  # noqa: PLC0415
        return SkillError(msg)

    async def _call(self, fn, *a, **kw):
        if self.sim.estop:
            raise self._error("E-stop is latched")
        try:
            return await asyncio.to_thread(fn, *a, **kw)
        except RuntimeError as e:   # PipelineError and servo errors
            raise self._error(str(e)) from e

    async def skill_probe(self, arm: str, x: float, y: float, frame: str = "fixture", label: str = "",
                          height_mm: float = 0.0, **_ignored) -> dict:
        if frame != "fixture":
            raise self._error("pin pipeline: probe needs frame='fixture'")
        tx, ty = self.to_table(x, y)
        contact = self.board_top_mm() + max(0.0, height_mm)
        res = await self._call(self.pipe.probe, self._robot(arm), tx, ty, contact,
                               hover_mm=float(self.opts["hover_mm"]), press_mm=float(self.opts["press_mm"]))
        fx, fy = self.to_fixture(*res["tip_mm"])
        return {"ok": True, "arm": arm, "target_fixture_mm": [round(x, 2), round(y, 2)],
                "tcp_fixture_mm": [round(fx, 2), round(fy, 2)], "touched": True,
                "plan": {"tilt_deg": round(res["tilt_deg"], 1)},
                "contact_height_mm": round(res["height_mm"] - self.board_top_mm(), 2),
                "probe": {"force_n": 0.0, "switch": True, "compression_mm": 0.0},
                "off_target_mm": round(res["off_target_mm"], 2),
                "warning": "pin pipeline: no contact sensor, the needle went to the planned height - confirm with the reading"}

    async def skill_retract(self, arm: str, distance: float | None = None) -> dict:
        await self._call(self.pipe.retract, self._robot(arm))
        return {"ok": True, "arm": arm}

    async def skill_home(self, arm: str) -> dict:
        await self._call(self.pipe.home, self._robot(arm))
        return {"ok": True, "arm": arm}

    async def skill_reseat(self, arm: str, dx_mm: float = 0.0, dy_mm: float = 0.0, lift_mm: float = 1.5) -> dict:
        """Lift, shift in the board plane (fixture mm directions) and set down again."""
        robot = self._robot(arm)
        a = self.pipe.arms[robot]
        tip = a.skeleton(a.way[-1])[-1]
        fx, fy = self.to_fixture(tip[0], tip[1])
        tx, ty = self.to_table(fx + dx_mm, fy + dy_mm)
        await self._call(self.pipe.probe, robot, tx, ty, float(tip[2]) + float(self.opts["press_mm"]),
                         hover_mm=max(float(lift_mm), 5.0), press_mm=float(self.opts["press_mm"]))
        return {"ok": True, "arm": arm, "touched": True, "probe": {"force_n": 0.0, "switch": True, "compression_mm": 0.0}}

    async def skill_check_pair(self, signal: dict, references: list[dict], frame: str = "fixture") -> dict:
        """No joint planning for two arms here: take the first reference; reach is checked when the arm moves."""
        ref = references[0] if references else {}
        return {"ok": bool(references), "reference": ref.get("id"), "tried": []}
