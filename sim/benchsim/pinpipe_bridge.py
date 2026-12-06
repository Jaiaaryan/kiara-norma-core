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

DEFAULTS = {"hover_mm": 20.0, "press_mm": 1.0, "zoom": True, "cone_deg": 30.0, "end_z_mm": 0.0}
CONFIG = Path(__file__).resolve().parents[1] / "config"
# Checkerboard inner corners in pipeline table mm (calibrate_table.py: 9x6 inner corners, 25 mm, origin at a corner)
CHECKER = {"nx": 9, "ny": 6, "square_mm": 25.0}
CAL_JOG_MIN_MM = -5.0   # the offset jog may go a little below the model's table plane (arm sits too high)


def offsets_path(bench: str) -> Path:
    return CONFIG / f"arm_offsets_{bench}.json"


def load_offsets(cfg: dict) -> dict[str, list[float]]:
    """Global per-arm offset [dx, dy, dz] in table mm (= checkerboard axes, z up), added to every pipeline target.
    Settings -> Arm offsets measures it: offset = where the model thinks the tip is - where it really is."""
    import json  # noqa: PLC0415
    p = offsets_path(cfg["bench"]["id"])
    saved = json.loads(p.read_text()) if p.exists() else {}
    return {a["name"]: [float(v) for v in (saved.get(a["name"]) or [0.0, 0.0, 0.0])][:3] for a in cfg["arms"]}


def save_offsets(cfg: dict, offsets: dict[str, list[float]]):
    import json  # noqa: PLC0415
    offsets_path(cfg["bench"]["id"]).write_text(
        json.dumps({k: [round(float(v), 2) for v in o] for k, o in offsets.items()}, indent=1) + "\n")
BASE_YAW_AXIS_URDF_Y = 0.042489   # = sim/pinpipe/elrobot_kinematics.py (that module needs scipy)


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


def twin_bases(cfg: dict) -> dict[str, dict]:
    """Arm base poses for the twin from the pipeline's per-arm calibration (table_to_robot_<name>.json), so the
    mirrored arms stand where the real ones are. Only numpy + json (works without the real-mode extras).
    Pipeline robot frame = URDF frame turned -90 deg about z, origin on the base yaw axis (elrobot_kinematics.py)."""
    import json  # noqa: PLC0415
    rj = PINPIPE / "robots.json"
    table_p = PINPIPE / "table_calibration.json"
    if not rj.exists() or not table_p.exists():
        return {}
    by_serial = {e["usb_serial"]: n for n, e in json.loads(rj.read_text()).items()}
    table = json.loads(table_p.read_text())
    table["markers_mm"] = {int(k): v for k, v in table["markers_mm"].items()}
    try:
        phi, shift, _ = fit_table_to_fixture(table, cfg["fixture"])
    except RuntimeError:
        return {}
    fx = cfg["fixture"]
    fa = math.radians(fx.get("yaw_deg", 0.0))
    top = float(fx["size"][2])   # sheet plane = fixture top (world z)
    # pivot where the fit is exact: the checkerboard centre (the arms were touch-calibrated there), at board height
    piv_f = np.asarray((fx.get("checker") or {}).get("center") or [0.0, 0.0], float) * 1000

    def rz(a):
        return np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1.0]])

    offsets = load_offsets(cfg)
    out = {}
    for a in cfg["arms"]:
        robot = by_serial.get(str((a.get("hardware") or {}).get("bus") or ""))
        p = PINPIPE / f"table_to_robot_{robot}.json"
        if robot is None or not p.exists():
            continue
        cal = json.loads(p.read_text())
        th, b = cal["theta"], np.asarray(cal["translation"], float)
        tilt = np.asarray(cal.get("tilt") or [0.0, 0.0], float)
        # The pipeline's model (calibrate_robot.py): robot m -> table: xy_t = Rz(-th) (p.xy - b.xy),
        # h = p.z - b.z - tilt . xy_t. Not rigid (tilt is a shear), so the twin gets the nearest rotation, exact at the
        # pivot. Then table -> fixture (marker fit phi, shift) -> world. Same chain as the real arm's IK, so the
        # mirrored twin needle lands where the pipeline aims the real one.
        Rt2 = rz(-th)[:2, :2]
        L = np.eye(3)
        L[:2, :2] = Rt2
        L[2, :2] = -tilt @ Rt2

        def robot_to_world(pr):
            xy_t = Rt2 @ (pr[:2] - b[:2])                       # m
            h = pr[2] - b[2] - tilt @ xy_t
            f_mm = rz(phi)[:2, :2] @ (xy_t * 1000) + shift
            w = np.asarray(fx["pos"][:2], float) + rz(fa)[:2, :2] @ (f_mm / 1000)
            return np.array([w[0], w[1], top + h])

        Lw = rz(phi + fa) @ L
        U, _, Vt = np.linalg.svd(Lw)
        Rw = U @ np.diag([1, 1, np.linalg.det(U @ Vt)]) @ Vt
        piv_t = np.linalg.inv(rz(phi)[:2, :2]) @ (piv_f - shift) / 1000          # pivot in table m
        h0 = float((cfg.get("pinpipe") or {}).get("pivot_height_mm", 16.5)) / 1000   # ~ board top (the HAT)
        piv_r = np.array([*(rz(th)[:2, :2] @ piv_t + b[:2]), b[2] + tilt @ piv_t + h0])
        t_w = robot_to_world(piv_r) - Rw @ piv_r
        # Settings -> Arm offsets: the pipeline aims the model tip at target + offset, so the real tip = model tip -
        # offset. Shift the twin arm by -offset (table mm -> world) so its needle shows where the real one is.
        off = np.asarray(offsets.get(a["name"], [0.0, 0.0, 0.0]), float)
        t_w = t_w - np.array([*(rz(phi + fa)[:2, :2] @ off[:2]), off[2]]) / 1000
        # URDF frame in the pipeline's robot frame: p_robot = Rz(-90) (p_urdf - (0, Y, 0)) (elrobot_kinematics.py)
        Rr = rz(-math.pi / 2)
        R_urdf = Rw @ Rr
        o_urdf = t_w + Rw @ Rr @ np.array([0.0, -BASE_YAW_AXIS_URDF_Y, 0.0])
        fwd = R_urdf[:, 1]   # URDF +y is the robot's forward
        yaw = math.degrees(math.atan2(fwd[1], fwd[0])) - 90.0
        out[a["name"]] = {"base": [round(float(v), 5) for v in o_urdf], "base_rot": np.round(R_urdf, 6).tolist(),
                          "yaw_deg": round((yaw + 180) % 360 - 180, 2), "robot": robot,
                          # fitted tool (needle tip + direction in the Gripper_Base link frame): replaces the holder model's
                          "tool_fit": {"offset": [float(v) for v in cal["tool_offset"]],
                                       "axis": [float(v) for v in cal.get("tool_axis", [0.0, 1.0, 0.0])]},
                          "rms_mm": cal.get("rms_mm"), "time": cal.get("created")}
    return out



class PinPipeBridge:
    driver = "pinpipe"
    SKILLS = ("probe", "retract", "home", "reseat", "check_pair", "move_joints", "move_relative")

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
        self.offsets = load_offsets(cfg)
        self.cal_target: dict[str, list[float]] = {}   # arm -> checkerboard corner it was last sent to (table mm)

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

    def _photo_source(self, default: str) -> str:
        """Same phone as the twin's top camera (Settings -> Top camera): its full-resolution photo endpoint."""
        url = (((self.cfg.get("cameras") or {}).get("overview") or {}).get("real") or {}).get("url") or ""
        if not url.startswith("http"):
            return default
        from urllib.parse import urlsplit  # noqa: PLC0415
        u = urlsplit(url)
        return f"{u.scheme}://{u.netloc}/photoaf.jpg"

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
            self.pipe = pipeline.PinPipeline(list(self.links.values()), source=self._photo_source(pipeline.PHOTO_SOURCE))
            by_robot = {self.pipe.arms[r].name: arm for arm, r in self.links.items()}
            self.pipe.on_target = lambda robot, q: self.sim.set_ghost(by_robot.get(robot, robot), q)
            self.phi, self.shift, self.fit_rms = fit_table_to_fixture(self.pipe.table, self.cfg["fixture"])
            pipeline.SAFETY = False   # real mode: user's call, no clearance / desk / other-arm checks
            if self.fit_rms > 5.0:
                self.sim.log("warn", f"pin pipeline: its marker layout and the fixture's differ by {self.fit_rms:.1f} mm rms "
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
        out = {}
        for arm, robot in self.links.items():   # one arm failing to answer must not stop the other's mirror
            try:
                out[arm] = self.pipe.arms[robot].angles()
            except Exception as e:  # noqa: BLE001
                self.fault = f"{arm} ({robot}): {e}"
        return out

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
        contact = self.board_top_mm() + max(0.0, height_mm) + float(self.opts["end_z_mm"])   # park higher
        ox, oy, oz = self.offsets.get(arm, [0.0, 0.0, 0.0])
        res = await self._call(self.pipe.probe, self._robot(arm), tx + ox, ty + oy, contact + oz,
                               hover_mm=float(self.opts["hover_mm"]), press_mm=float(self.opts["press_mm"]),
                               cone_deg=float(self.opts["cone_deg"]))
        fx, fy = self.to_fixture(res["tip_mm"][0] - ox, res["tip_mm"][1] - oy)   # real tip = model tip - offset
        return {"ok": True, "arm": arm, "target_fixture_mm": [round(x, 2), round(y, 2)],
                "tcp_fixture_mm": [round(fx, 2), round(fy, 2)], "touched": True,
                "plan": {"tilt_deg": round(res["tilt_deg"], 1),
                         "arm_gap_mm": None if res.get("gap_mm") is None else round(res["gap_mm"], 1)},
                "contact_height_mm": round(res["height_mm"] - self.board_top_mm(), 2),
                "probe": {"force_n": 0.0, "switch": True, "compression_mm": 0.0},
                "off_target_mm": round(res["off_target_mm"], 2),
                "warning": "pin pipeline: no contact sensor, the needle went to the planned height - confirm with the reading"}

    async def skill_retract(self, arm: str, distance: float | None = None) -> dict:
        await self._call(self.pipe.retract, self._robot(arm))
        return {"ok": True, "arm": arm}

    async def skill_home(self, arm: str) -> dict:
        """The twin's home pose (bench yaml arms[].home, same URDF angles): lift first if the tip is low."""
        robot = self._robot(arm)
        q_home = next(a["home"] for a in self.cfg["arms"] if a["name"] == arm)
        await self._call(self.pipe.move_to_angles, robot, q_home, lift_first=True, min_height_mm=15.0)
        return {"ok": True, "arm": arm}

    async def skill_move_joints(self, arm: str, q: list[float]) -> dict:
        res = await self._call(self.pipe.move_to_angles, self._robot(arm), q)
        return {"ok": True, "arm": arm, "tip_height_mm": round(res["height_mm"], 1)}

    async def skill_move_relative(self, arm: str, dx: float = 0, dy: float = 0, dz: float = 0, speed: float = 0.03) -> dict:
        """Straight tip move by (dx, dy, dz) world metres; the needle keeps its direction."""
        fa = math.radians(self.cfg["fixture"].get("yaw_deg", 0.0))
        fdx = (math.cos(fa) * dx + math.sin(fa) * dy) * 1000    # world -> fixture mm (rotation only)
        fdy = (-math.sin(fa) * dx + math.cos(fa) * dy) * 1000
        c, s_ = math.cos(self.phi), math.sin(self.phi)          # fixture -> table (linear part of to_table)
        tdx, tdy = c * fdx + s_ * fdy, -s_ * fdx + c * fdy
        res = await self._call(self.pipe.jog_tip, self._robot(arm), tdx, tdy, dz * 1000)
        return {"ok": True, "arm": arm, "tip_height_mm": round(res["height_mm"], 1)}

    async def skill_reseat(self, arm: str, dx_mm: float = 0.0, dy_mm: float = 0.0, lift_mm: float = 1.5) -> dict:
        """Lift, shift in the board plane (fixture mm directions) and set down again."""
        robot = self._robot(arm)
        a = self.pipe.arms[robot]
        tip = a.skeleton(a.way[-1])[-1]
        fx, fy = self.to_fixture(tip[0], tip[1])
        tx, ty = self.to_table(fx + dx_mm, fy + dy_mm)
        await self._call(self.pipe.probe, robot, tx, ty, float(tip[2]) + float(self.opts["press_mm"]),
                         hover_mm=max(float(lift_mm), 5.0), press_mm=float(self.opts["press_mm"]), keep_direction=True)
        return {"ok": True, "arm": arm, "touched": True, "probe": {"force_n": 0.0, "switch": True, "compression_mm": 0.0}}

    async def skill_check_pair(self, signal: dict, references: list[dict], frame: str = "fixture") -> dict:
        """No joint planning for two arms here: take the first reference; reach is checked when the arm moves."""
        ref = references[0] if references else {}
        return {"ok": bool(references), "reference": ref.get("id"), "tried": []}

    # ---------------------------------------------------------------- global arm offsets (Settings -> Arm offsets)
    def _tip(self, robot: str) -> dict:
        return self.pipe.jog_tip(robot, 0.0, 0.0, 0.0)   # no move: model tip in table mm + height

    async def cal_goto(self, arm: str, x_mm: float, y_mm: float, height_mm: float) -> dict:
        """Needle (with the current offset) onto checkerboard corner (x, y) table mm, height_mm above the sheet."""
        robot = self._robot(arm)
        ox, oy, oz = self.offsets.get(arm, [0.0, 0.0, 0.0])
        await self._call(self.pipe.probe, robot, x_mm + ox, y_mm + oy, height_mm + oz,
                         hover_mm=float(self.opts["hover_mm"]), press_mm=0.0)
        self.cal_target[arm] = [float(x_mm), float(y_mm), float(height_mm)]
        return await self.cal_state(arm)

    async def cal_jog(self, arm: str, dx: float, dy: float, dz: float) -> dict:
        """Straight tip move in table mm (checkerboard axes, z up); may go a little below the model's table plane."""
        await self._call(self.pipe.jog_tip, self._robot(arm), dx, dy, dz, min_height_mm=CAL_JOG_MIN_MM)
        return await self.cal_state(arm)

    async def cal_lift(self, arm: str) -> dict:
        """Back up to hover height above where the needle is (after a descent or a jog)."""
        robot = self._robot(arm)
        await self._call(self.pipe.retract, robot)
        h = (await self._call(self._tip, robot))["height_mm"]
        if h < float(self.opts["hover_mm"]):
            await self._call(self.pipe.jog_tip, robot, 0.0, 0.0, float(self.opts["hover_mm"]) - h,
                             min_height_mm=CAL_JOG_MIN_MM)
        return await self.cal_state(arm)

    async def cal_state(self, arm: str) -> dict:
        t = await self._call(self._tip, self._robot(arm))
        out = {"ok": True, "arm": arm, "model_tip_mm": [round(t["tip_mm"][0], 2), round(t["tip_mm"][1], 2),
                                                        round(t["height_mm"], 2)],
               "target_mm": self.cal_target.get(arm), "offset_mm": self.offsets.get(arm)}
        if arm in self.cal_target:   # offset that would put the needle where it is now onto the target
            tgt = self.cal_target[arm]
            out["measured_offset_mm"] = [round(out["model_tip_mm"][i] - (tgt[i] if i < 2 else 0.0), 2) for i in range(3)]
        return out

    async def cal_accept(self, arm: str, with_z: bool) -> dict:
        """The needle is now exactly on the corner (touching when with_z): save offset = model tip - corner."""
        if arm not in self.cal_target:
            raise self._error("send the arm to a checkerboard corner first")
        st = await self.cal_state(arm)
        off = list(st["measured_offset_mm"])
        if not with_z:
            off[2] = self.offsets.get(arm, [0.0, 0.0, 0.0])[2]
        self.offsets[arm] = off
        save_offsets(self.cfg, self.offsets)
        return await self.cal_state(arm)
