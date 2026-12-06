"""FastAPI server: REST for skills/vision/instruments + WebSocket stream of the digital twin.

Run: cd sim && uv run uvicorn benchsim.server:app --port 8765
"""
from __future__ import annotations

import asyncio
import json
import math
import time
from contextlib import asynccontextmanager
from typing import Literal

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

from .dut import check as check_program, read_pi_source
from . import armcal as armcal_mod, instruments, topcam, vision
from .boards import list_boards, load_board
from .electrical import DMM_MODES
from .scene import list_benches
from .sim import Simulator
from .skills import SkillError, Skills

sim: Simulator | None = None
skills: Skills | None = None
tracker: topcam.TopCamTracker | None = None
armcal: armcal_mod.ArmCal | None = None
active_skills = 0


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global sim, skills, tracker, armcal
    sim = Simulator()
    skills = Skills(sim)
    armcal = armcal_mod.ArmCal(sim)
    sim.start()
    tracker = topcam.TopCamTracker(sim)
    sim.camera_source = "twin"   # sim mode = twin cameras; /api/mode switches to the real top camera
    tracker.start()
    yield
    tracker.stop()
    sim.stop()


app = FastAPI(title="PCB bench twin", lifespan=lifespan,
              telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False})
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def _jsonable(o):
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    return o


# ------------------------------------------------------------------ scene / state
@app.get("/api/health")
def health():
    return {"ok": True, "mode": sim.mode, "bench": sim.cfg["bench"]["id"], "board": sim.board["id"],
            "scene_version": sim.scene_version}


# ------------------------------------------------------------------ bench profiles
@app.get("/api/benches")
def benches():
    return {"current": sim.cfg["bench"]["id"],
            "benches": [{k: b.get(k, "") for k in ("id", "name", "description")} for b in list_benches()]}


class BenchReq(BaseModel):
    id: str


@app.post("/api/bench")
async def set_bench(req: BenchReq):
    """Swap the whole bench (lab <-> hackathon). Sim mode only, nothing may be moving."""
    if sim.mode == "real":
        return {"ok": False, "error": "switch to simulation before changing the bench"}
    if any(c.traj is not None for c in sim.ctrl.values()):
        return {"ok": False, "error": "robot is moving"}
    if req.id == sim.cfg["bench"]["id"]:
        return {"ok": True, "bench": req.id, "scene_version": sim.scene_version}
    try:
        await asyncio.to_thread(sim.load_bench, req.id)
        tracker.reload()
        sim.camera_source = "twin"
        tracker.start()
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "bench": req.id, "scene_version": sim.scene_version}


# ------------------------------------------------------------------ device under test (program on the board)
@app.get("/api/dut")
def dut():
    ssh = _dut_ssh() or {}
    return _jsonable({**sim.dut.describe(), "ssh_configured": bool(ssh.get("host"))})


class DeployReq(BaseModel):
    code: str
    name: str | None = None
    operator_confirmed: bool = False


def _dut_ssh() -> dict | None:
    return (sim.cfg.get("dut") or {}).get("ssh")


class CheckReq(BaseModel):
    code: str


@app.post("/api/dut/check")
def dut_check(req: CheckReq):
    """Vibe: is the program acceptable (whitelist interpreter) and what does it switch? Nothing is run."""
    return _jsonable(check_program(req.code))


@app.get("/api/dut/repair-source")
def repair_source():
    ssh = _dut_ssh()
    if sim.mode != "real" or not sim.dut.info:
        raise HTTPException(409, "A physical board is required.")
    if not ssh or not ssh.get("host"):
        return {"code": None}
    return {"code": read_pi_source(sim.dut.name, ssh)}


@app.post("/api/dut/deploy")
async def dut_deploy(req: DeployReq):
    """Put a new program on the board. sim: interpreted (never executed); real: ssh or the operator."""
    def run():
        with sim.lock:
            t = sim.data.time
        return sim.dut.deploy(req.code, req.name, t, sim.mode, _dut_ssh(), req.operator_confirmed)
    res = await asyncio.to_thread(run)
    sim.log("dut" if res.get("ok") else "dut_error",
            f"deploy v{res.get('version')} ({res.get('deployed')})" if res.get("ok") else f"deploy rejected: {res.get('error')}")
    return _jsonable(res)


class ResetReq(BaseModel):
    operator_confirmed: bool = False


@app.post("/api/dut/reset")
async def dut_reset(req: ResetReq = ResetReq()):
    def run():
        with sim.lock:
            t = sim.data.time
        return sim.dut.reset(t, sim.mode, _dut_ssh(), req.operator_confirmed)
    res = await asyncio.to_thread(run)
    if res.get("ok"):
        sim.log("dut", "original program restored")
    return _jsonable(res)


@app.get("/api/scene")
def scene():
    return _jsonable(sim.meta)


@app.get("/api/state")
def state():
    return _jsonable(sim.snapshot())


@app.get("/api/boards")
def boards():
    return list_boards()


class BoardReq(BaseModel):
    id: str | None = None
    offset_mm: list[float] | None = None
    yaw_deg: float | None = None


@app.post("/api/board")
async def set_board(req: BoardReq):
    if sim.mode == "real":
        raise HTTPException(409, "Switch to Simulation before changing the board geometry")
    for c in sim.ctrl.values():
        if c.traj is not None:
            raise HTTPException(409, "robot is moving")
    off = [req.offset_mm[0] / 1000, req.offset_mm[1] / 1000] if req.offset_mm else None
    await asyncio.to_thread(sim.load, req.id, off, req.yaw_deg)
    tracker.reload()
    return {"ok": True, "board": sim.board["id"], "scene_version": sim.scene_version}


@app.get("/api/board/preview/{board_id}")
def board_preview(board_id: str):
    """Expanded layout of any board json (presentation showcase renders it; does not touch the sim)."""
    if not board_id.replace("_", "").isalnum():
        raise HTTPException(400, "bad board id")
    try:
        return _jsonable(load_board(board_id))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))


@app.get("/api/board/definition")
def board_definition():
    """Ground-truth layout (sim only - the AI must not use this)."""
    return _jsonable(sim.board)


class BoardNudgeReq(BaseModel):
    direction: Literal["push", "pull"]


@app.post("/api/board/nudge")
async def nudge_board(req: BoardNudgeReq):
    if active_skills:
        raise HTTPException(409, "Wait for the current robot skill to finish")
    try:
        moved = sim.nudge_board(1 if req.direction == "push" else -1)
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    return {"moved": moved}


class BoardPlaceReq(BaseModel):
    cx_mm: float
    cy_mm: float


@app.post("/api/board/place")
async def place_board(req: BoardPlaceReq):
    """Alt+click push / pull in the 3D view: move the board centre to a fixture-frame point (sim only)."""
    if active_skills:
        raise HTTPException(409, "Wait for the current robot skill to finish")
    try:
        moved = sim.place_board(req.cx_mm, req.cy_mm)
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    return {"moved": moved}


class ModeReq(BaseModel):
    mode: str


@app.post("/api/mode")
async def set_mode(req: ModeReq):
    try:
        await asyncio.to_thread(sim.set_mode, req.mode)
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    # real mode = real top camera (live board pose -> twin), sim mode = rendered twin cameras
    want = "real" if sim.mode == "real" and tracker.cal is not None else "twin"
    if want != sim.camera_source:
        sim.camera_source = want
        if want == "real":
            try:
                await asyncio.to_thread(lambda: tracker.process(tracker.grab()))
            except Exception as e:  # noqa: BLE001
                sim.log("warn", f"top camera: {e}")
        else:
            await asyncio.to_thread(sim.reset_board_pose)
        sim.log("scene", f"overview camera -> {want}")
    return {"ok": True, "mode": sim.mode, "hardware": sim.hw.status() if sim.hw else None}


# ------------------------------------------------------------------ real robot (NormaCore Station, station.py)
@app.get("/api/robot/station")
async def robot_station():
    """Read-only look at the Station (works in sim mode): which servo buses it sees, their role and calibration."""
    from .station import DEFAULTS, probe_station
    if sim.mode == "real" and sim.hw is not None and hasattr(sim.hw, "buses"):
        return {"url": sim.hw.url, "reachable": True, "buses": sim.hw.status()["buses"], "connected": True}
    import os
    url = os.environ.get("STATION_URL") or (sim.cfg.get("real") or {}).get("station_url") or DEFAULTS["station_url"]
    try:
        r = await asyncio.wait_for(probe_station(url), 8)
    except Exception as e:  # noqa: BLE001
        r = {"url": url, "reachable": False, "buses": [], "error": str(e)}
    arms = {a["name"]: (a.get("hardware") or {}).get("bus") for a in sim.cfg["arms"]}
    return {**r, "connected": False, "configured": arms, "driver": (sim.cfg.get("real") or {}).get("driver", "station")}


class TorqueReq(BaseModel):
    arm: str
    enabled: bool


@app.post("/api/robot/torque")
def robot_torque(req: TorqueReq):
    """Hold (true) or release (false) a real arm. Released = limp: support it first; the twin follows it by hand."""
    try:
        sim.set_torque(req.arm, req.enabled)
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    return {"ok": True, "hardware": sim.hw.status() if sim.hw else None}


class ArmReq(BaseModel):
    arm: str | None = None


@app.post("/api/robot/sync")
def robot_sync(req: ArmReq):
    """Twin <- measured joints (after the real arm stopped short or was moved by hand)."""
    return {"ok": True, "synced": sim.sync_from_real(req.arm)}


# ------------------------------------------------------------------ arm base teaching (armcal.py)
@app.get("/api/armcal")
def armcal_status(arm: str):
    if arm not in sim.ctrl:
        raise HTTPException(404, f"unknown arm {arm}")
    return {**armcal.status(arm), "targets": armcal.targets()}


class TouchReq(BaseModel):
    arm: str
    target: str | None = None
    force: bool = False
    height_mm: float = 10.0


def _armcal_call(fn, *a, **kw):
    try:
        return _jsonable(fn(*a, **kw))
    except (ValueError, RuntimeError, FileNotFoundError) as e:
        raise HTTPException(409, str(e)) from e


@app.post("/api/armcal/record")
def armcal_record(req: TouchReq):
    """The needle is on target `target` now: store the arm's joints (measured in real mode)."""
    return _armcal_call(armcal.record, req.arm, req.target)


@app.post("/api/armcal/remove")
def armcal_remove(req: TouchReq):
    return _armcal_call(armcal.remove, req.arm, req.target)


@app.post("/api/armcal/fit")
def armcal_fit(req: TouchReq):
    return _armcal_call(armcal.fit, req.arm)


@app.post("/api/armcal/kiara")
def armcal_kiara(req: TouchReq):
    """Base pose from the kiara console's taught fit (robot/calibration/table_grid.yaml). Not installed yet."""
    return _armcal_call(armcal.from_kiara, req.arm)


@app.post("/api/armcal/install")
def armcal_install(req: TouchReq):
    if any(c.traj is not None for c in sim.ctrl.values()):
        raise HTTPException(409, "wait for motion to stop")
    return _armcal_call(armcal.install, req.arm, force=req.force)


@app.post("/api/armcal/reset")
def armcal_reset(req: TouchReq):
    return _armcal_call(armcal.reset, req.arm)


@app.post("/api/armcal/goto")
async def armcal_goto(req: TouchReq):
    """Check a target: needle straight down, height_mm above it (planned, collision-free)."""
    t = next((t for t in armcal.targets() if t["id"] == req.target), None)
    if t is None:
        raise HTTPException(404, f"unknown target {req.target}")
    if sim.estop:
        raise HTTPException(423, "E-stop active")
    xyz = [t["world"][0], t["world"][1], t["world"][2] + req.height_mm / 1000]
    try:
        return _jsonable(await skills.move_to(req.arm, xyz))
    except SkillError as e:
        return {"ok": False, "error": str(e)}


class OverrideReq(BaseModel):
    value: float


class HolderReq(BaseModel):
    mount_offset_deg: float


@app.get("/api/holder")
def holder_get():
    return {"mount_offset_deg": float(sim.cfg["gripper"].get("mount_offset_deg", 0.0)),
            "roll_deg": float(sim.cfg["gripper"].get("roll_deg", 0.0))}


@app.post("/api/holder")
def holder_set(req: HolderReq):
    """Probe-holder twist on the motor-7 horn (both arms); saved per bench, scene rebuilt."""
    from .scene import holder_path
    holder_path(sim.cfg["bench"]["id"]).write_text(json.dumps({"mount_offset_deg": req.mount_offset_deg}) + "\n")
    try:
        sim.apply_holder_offset()
    except RuntimeError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, **holder_get()}


@app.post("/api/override")
def set_override(req: OverrideReq):
    sim.override = float(min(1.0, max(0.0, req.value)))
    return {"ok": True, "override": sim.override}


class EstopReq(BaseModel):
    on: bool


@app.post("/api/estop")
def estop(req: EstopReq):
    sim.estop = req.on
    if req.on:
        sim.halt()
    sim.log("estop", "E-STOP" if req.on else "E-stop released")
    return {"ok": True, "estop": sim.estop}


# ------------------------------------------------------------------ skills
class SkillReq(BaseModel):
    args: dict = {}


SKILLS = {"home", "move_joints", "move_to", "move_relative", "probe", "retract", "probe_pad", "reseat", "check_pair"}


def _pinpipe():
    """The pin-pipeline bridge while real mode runs on it (real.driver: pinpipe), else None."""
    hw = sim.hw if sim is not None and sim.mode == "real" else None
    return hw if getattr(hw, "driver", "") == "pinpipe" and getattr(hw, "connected", False) else None


class PinLocateReq(BaseModel):
    query: str
    height_mm: float = 0.0


@app.post("/api/pin/locate")
async def pin_locate(req: PinLocateReq):
    """Pin pipeline vision: find the described point on the top-camera photo (Claude through the Claude Code CLI),
    return fixture mm for a feature `height_mm` above the board top. The arms must be parked out of the picture."""
    pin = _pinpipe()
    if pin is None:
        raise HTTPException(409, "the pin pipeline is not connected (real mode with real.driver: pinpipe)")
    try:
        res = await pin.locate(req.query, req.height_mm)
    except RuntimeError as e:
        sim.log("error", f"pin locate: {e}")
        return {"ok": False, "found": False, "error": str(e)}
    sim.log("vision", f"pin locate '{req.query[:60]}': "
                      + (f"({res['x_mm']}, {res['y_mm']}) mm, {res['confidence']}" if res["found"] else "not found"))
    return {"ok": True, **res}


# ------------------------------------------------------------------ global arm offsets (pin pipeline, table mm)
def _pin_or_409():
    pin = _pinpipe()
    if pin is None:
        raise HTTPException(409, "connect the real robot first (real mode, pin pipeline)")
    return pin


@app.get("/api/armoffset")
def armoffset_get():
    """Per-arm offsets + the checkerboard (table mm) for the click-to-calibrate view in Settings."""
    from .pinpipe_bridge import CHECKER, PINPIPE, load_offsets
    pin = _pinpipe()
    markers = {}
    tp = PINPIPE / "table_calibration.json"
    if tp.exists():
        markers = json.loads(tp.read_text()).get("markers_mm", {})
    return {"offsets": pin.offsets if pin else load_offsets(sim.cfg), "checker": CHECKER, "markers": markers,
            "connected": pin is not None, "arms": list(pin.links) if pin else [],
            "targets": pin.cal_target if pin else {}}


class OffsetReq(BaseModel):
    arm: str
    offset_mm: list[float]


@app.post("/api/armoffset/set")
def armoffset_set(req: OffsetReq):
    from .pinpipe_bridge import load_offsets, save_offsets
    if req.arm not in {a["name"] for a in sim.cfg["arms"]} or len(req.offset_mm) != 3:
        raise HTTPException(400, "arm unknown or offset is not [dx, dy, dz]")
    pin = _pinpipe()
    offs = pin.offsets if pin else load_offsets(sim.cfg)
    offs[req.arm] = [float(v) for v in req.offset_mm]
    save_offsets(sim.cfg, offs)
    sim.log("armcal", f"{req.arm} offset {offs[req.arm]} mm")
    _twin_follow_offsets()
    return {"ok": True, "offsets": offs}


def _twin_follow_offsets():
    """The twin's arm bases include the offsets (pinpipe_bridge.twin_bases): rebuild so the mirror stays on the real tip."""
    try:
        sim.apply_arm_calibration()
    except RuntimeError as e:
        sim.log("warn", f"twin arms not updated to the new offset yet ({e}): restart the sim")


class OffsetMoveReq(BaseModel):
    arm: str
    x_mm: float = 0.0
    y_mm: float = 0.0
    z_mm: float = 0.0
    with_z: bool = False


async def _offset_call(coro):
    try:
        return _jsonable(await coro)
    except SkillError as e:
        sim.log("skill_error", f"arm offset: {e}")
        return {"ok": False, "error": str(e)}


@app.post("/api/armoffset/goto")
async def armoffset_goto(req: OffsetMoveReq):
    """Needle onto checkerboard corner (x, y) table mm, z_mm above the sheet (with the arm's current offset)."""
    pin = _pin_or_409()
    if sim.estop:
        raise HTTPException(423, "E-stop active")
    sim.log("skill", f"offset check: {req.arm} -> corner ({req.x_mm:.0f}, {req.y_mm:.0f}) +{req.z_mm} mm")
    return await _offset_call(pin.cal_goto(req.arm, req.x_mm, req.y_mm, req.z_mm))


@app.post("/api/armoffset/jog")
async def armoffset_jog(req: OffsetMoveReq):
    pin = _pin_or_409()
    if sim.estop:
        raise HTTPException(423, "E-stop active")
    return await _offset_call(pin.cal_jog(req.arm, req.x_mm, req.y_mm, req.z_mm))


@app.post("/api/armoffset/accept")
async def armoffset_accept(req: OffsetMoveReq):
    pin = _pin_or_409()
    res = await _offset_call(pin.cal_accept(req.arm, req.with_z))
    if res.get("ok"):
        sim.log("armcal", f"{req.arm} offset measured + saved: {res['offset_mm']} mm")
        _twin_follow_offsets()
    return res


@app.post("/api/armoffset/lift")
async def armoffset_lift(req: OffsetMoveReq):
    pin = _pin_or_409()
    return await _offset_call(pin.cal_lift(req.arm))


@app.post("/api/skills/{name}")
async def run_skill(name: str, req: SkillReq):
    global active_skills
    if name not in SKILLS:
        raise HTTPException(404, f"unknown skill {name}; available: {sorted(SKILLS)}")
    if sim.estop:
        raise HTTPException(423, "E-stop active")
    fn = getattr(skills, name)
    # real.driver pinpipe: the arms it drives are moved by our pipeline (own IK + servo control, sim/pinpipe),
    # not by the twin's planner. Arms it does not drive stay with the twin.
    pin = _pinpipe()
    if pin is not None:
        arm = req.args.get("arm")
        if name in pin.SKILLS and (arm in pin.links or (name == "check_pair" and pin.links)):
            fn = getattr(pin, f"skill_{name}")
        elif arm in pin.links:
            return {"ok": False, "error": f"{name} is not available for {arm}: the pin pipeline drives this arm "
                                          f"(it offers {', '.join(pin.SKILLS)})"}
    sim.log("skill", f"{name} {json.dumps(req.args)[:120]}")
    active_skills += 1
    try:
        res = await fn(**req.args)
    except SkillError as e:
        sim.log("skill_error", f"{name}: {e}")
        return {"ok": False, "error": str(e)}
    except TypeError as e:
        raise HTTPException(400, f"bad args for {name}: {e}") from e
    finally:
        active_skills -= 1
        if req.args.get("arm"):
            sim.clear_ghost(req.args["arm"])   # the shadow shows the end of a running motion only
    return _jsonable(res)


@app.post("/api/halt")
def halt():
    sim.halt()
    return {"ok": True}


# ------------------------------------------------------------------ instruments
class DmmModeReq(BaseModel):
    mode: str


@app.post("/api/instruments/dmm/mode")
async def dmm_mode(req: DmmModeReq):
    if req.mode not in DMM_MODES:
        raise HTTPException(400, f"mode must be one of {DMM_MODES}")
    return await setup(SetupReq(dmm_mode=req.mode))


class SetupReq(BaseModel):
    dmm_mode: str | None = None        # DCV | ACV | FREQ
    scope: str | None = None           # "dc" | "waveform" | None (leave as is)
    expect_v: float | None = None      # expected level / high level (V) - sets V/div + trigger level
    expect_hz: float | None = None     # expected frequency - sets the timebase


def _operator_text(req: SetupReq, cfg: dict | None) -> str:
    out = []
    if req.dmm_mode:
        out.append(f"DMM: function {dict(DCV='DC V', ACV='AC V', FREQ='Hz')[req.dmm_mode]}, autorange")
    if cfg:
        out.append(f"Scope CH1: DC coupling, probe 1X, {cfg['vdiv']:g} V/div, position {cfg['pos_div']:g} div, "
                   f"{cfg['tdiv'] * 1e3:g} ms/div, trigger CH1 rising {cfg['trig_level']:g} V (auto), "
                   f"measure: {', '.join(cfg['measure'])}")
    return "; ".join(out)


@app.post("/api/instruments/setup")
async def setup(req: SetupReq):
    """Automatic instrument setup for the next measurement (sim: instant, real: SCPI if configured).
    Without SCPI in real mode the setup is returned as text for the operator (needs_operator=true)."""
    if req.dmm_mode and req.dmm_mode not in DMM_MODES:
        raise HTTPException(400, f"dmm_mode must be one of {DMM_MODES}")
    # compute the scope settings with the simulator's scope model (same rules for sim and real)
    from .electrical import Scope
    tmp = Scope()
    tmp.cfg = dict(sim.scope.cfg)
    cfg = tmp.preset(req.scope, req.expect_v, req.expect_hz) if req.scope and sim.has_scope else None
    if sim.mode == "real":
        done, todo = [], []
        ic = sim.cfg["instruments"]
        if req.dmm_mode:
            if ic["dmm"].get("scpi"):
                await asyncio.to_thread(instruments.setup_dmm, ic["dmm"]["scpi"], req.dmm_mode)
                done.append("dmm")
            else:
                todo.append("dmm")
        if cfg:
            if ic.get("scope", {}).get("scpi"):
                await asyncio.to_thread(instruments.setup_scope, ic["scope"]["scpi"], cfg)
                done.append("scope")
            else:
                todo.append("scope")
        if req.dmm_mode:
            sim.dmm.mode = req.dmm_mode
        if cfg:
            sim.scope.cfg = cfg
        return {"ok": True, "applied": done, "needs_operator": bool(todo), "operator_text": _operator_text(req, cfg),
                "scope": cfg, "dmm_mode": sim.dmm.mode}
    if req.dmm_mode:
        sim.dmm.mode = req.dmm_mode
    if cfg:
        sim.scope.cfg = cfg
    sim.log("instr", f"auto setup: {_operator_text(req, cfg)}")
    return {"ok": True, "applied": ["dmm"] * bool(req.dmm_mode) + ["scope"] * bool(cfg), "needs_operator": False,
            "operator_text": _operator_text(req, cfg), "scope": sim.scope.cfg, "dmm_mode": sim.dmm.mode}


@app.post("/api/instruments/scope/autoset")
async def scope_autoset():
    """Front-panel Autoset on the signal that is connected right now."""
    if not sim.has_scope:
        return {"ok": False, "error": "no scope on this bench"}
    if sim.mode == "real":
        addr = sim.cfg["instruments"]["scope"].get("scpi")
        if not addr:
            return {"ok": True, "needs_operator": True, "operator_text": "Press AUTOSET on the scope"}
        await asyncio.to_thread(instruments.autoset_scope, addr)
        return {"ok": True, "needs_operator": False}
    rel, _ = sim.measured_signal()
    cfg = sim.scope.autoset(rel)
    sim.log("instr", f"scope autoset: {cfg['vdiv']:g} V/div, {cfg['tdiv'] * 1e3:g} ms/div")
    return {"ok": True, "needs_operator": False, "scope": cfg}


class RecordReq(BaseModel):
    seconds: float = 8.0
    hz: float = 10.0


@app.post("/api/instruments/dmm/record")
async def dmm_record(req: RecordReq):
    """Log the DMM for a while (slow switching signals: relays, blinkers). Samples = what the display shows.
    sim: sim time; real: SCPI polling if configured, otherwise ok=false -> the client records the display by camera."""
    seconds = float(min(60.0, max(0.5, req.seconds)))
    hz = float(min(50.0, max(1.0, req.hz)))
    scpi = sim.cfg["instruments"]["dmm"].get("scpi")
    if sim.mode == "real" and not scpi:
        return {"ok": False, "error": "the multimeter has no remote interface: record its display with the camera"}
    samples = []
    loop = asyncio.get_running_loop()
    if sim.mode == "real":
        t0 = loop.time()
        while (t := loop.time() - t0) < seconds and not sim.estop:
            try:
                r = await asyncio.to_thread(instruments.read_dmm, scpi, sim.dmm.mode)
            except OSError as e:
                return {"ok": False, "error": str(e)}
            if isinstance(r.get("value"), (int, float)):
                samples.append([round(t, 3), r["value"]])
            await asyncio.sleep(max(0.0, 1 / hz - (loop.time() - t0 - t)))
        return {"ok": True, "source": "scpi", "mode": sim.dmm.mode, "unit": "Hz" if sim.dmm.mode == "FREQ" else "V", "samples": samples}
    with sim.lock:
        t0 = sim.data.time
    k = 0
    while True:
        with sim.lock:
            t = sim.data.time - t0
            if t >= k / hz:
                st = sim.dmm_state()
                samples.append([round(t, 3), st["value"]])
                k = int(t * hz) + 1
        if t >= seconds or sim.estop:
            break
        await asyncio.sleep(min(0.02, 0.5 / hz))
    return {"ok": not sim.estop, "source": "sim", "mode": sim.dmm.mode, "update_hz": sim.dmm.update_hz, "samples": samples}


@app.get("/api/instruments/{name}")
async def read_instrument(name: str):
    """API reading (SCPI in real mode if configured, simulated values in sim mode)."""
    cfg = sim.cfg["instruments"].get(name)
    if cfg is None:
        raise HTTPException(404, name)
    if sim.mode == "real":
        if not cfg.get("scpi"):
            return {"ok": False, "error": f"no SCPI address configured for {name}"}
        try:
            if name == "dmm":
                return {"ok": True, **await asyncio.to_thread(instruments.read_dmm, cfg["scpi"], sim.dmm.mode)}
            return {"ok": True, **await asyncio.to_thread(instruments.read_scope, cfg["scpi"])}
        except OSError as e:
            return {"ok": False, "error": str(e)}
    with sim.lock:
        st = sim.dmm_state() if name == "dmm" else sim.instrument_state()[name]
    return {"ok": True, "source": "sim", **_jsonable(st)}


# ------------------------------------------------------------------ vision
class LocateReq(BaseModel):
    image: str
    fovy_deg: float
    px_per_mm: float = 8.0


@app.post("/api/vision/locate_pcb")
async def locate_pcb(req: LocateReq):
    img = vision.decode_image(req.image)
    version = sim.scene_version
    fx = sim.meta["fixture"]
    plane = (sim.meta["board"]["top_z"] - fx["top_z"]) * 1000
    try:
        K = dist = None
        cal = tracker.cal if tracker else None
        real_cam = sim.mode == "real" or sim.camera_source == "real"
        if real_cam and cal and list(img.shape[1::-1]) == cal["image_size"]:   # real top cam: true lens
            K, dist = np.array(cal["K"]), np.array(cal["dist"])
        res = await asyncio.to_thread(vision.locate_fixture, img, fx, req.fovy_deg, plane, req.px_per_mm, K, dist)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if sim.scene_version != version:
        return {"ok": False, "error": "Board changed during localization; capture a fresh frame"}
    tb = (tracker.status or {}).get("board") if tracker else None
    if tb and time.time() - tracker.status.get("t", 0) < 3:     # live template tracking beats the colour outline
        res["board"] = {"cx_mm": tb["cx_mm"], "cy_mm": tb["cy_mm"], "w_mm": sim.board["size"][0],
                        "h_mm": sim.board["size"][1], "yaw_deg": tb["yaw_deg"], "source": "topcam"}
    if res["board"]:
        b = res["board"]
        xy = skills.fixture_to_world(b["cx_mm"], b["cy_mm"])
        sim.set_keepout_from_board({"cx": xy[0], "cy": xy[1], "w": b["w_mm"] / 1000, "h": b["h_mm"] / 1000,
                                    "yaw_deg": b["yaw_deg"] + sim.cfg["fixture"]["yaw_deg"]})
    return {"ok": True, **res}


class CropReq(BaseModel):
    image_id: str
    center_mm: list[float]
    size_mm: float
    out_px: int = 900
    grid_mm: float = 5.0
    marks: list[dict] | None = None


@app.post("/api/vision/crop")
def crop(req: CropReq):
    try:
        return {"ok": True, **vision.crop_with_grid(req.image_id, tuple(req.center_mm), req.size_mm, req.out_px,
                                                    req.grid_mm, req.marks)}
    except KeyError as e:
        raise HTTPException(404, str(e)) from e


class SnapReq(BaseModel):
    image_id: str
    x_mm: float
    y_mm: float
    radius_mm: float = 2.0


@app.post("/api/vision/snap")
def snap(req: SnapReq):
    try:
        return {"ok": True, **vision.snap_to_feature(req.image_id, req.x_mm, req.y_mm, req.radius_mm)}
    except KeyError as e:
        raise HTTPException(404, str(e)) from e


# ------------------------------------------------------------------ real top camera (IP webcam)
def _topcam_cfg() -> dict:
    c = tracker.cfg() if tracker else None
    if not c:
        raise HTTPException(404, "this bench has no real top camera (cameras.overview.real.url)")
    return c


@app.get("/api/topcam/status")
def topcam_status():
    c = tracker.cfg() if tracker else None
    cal = tracker.cal if tracker else None
    return _jsonable({
        "configured": bool(c), "url": (c or {}).get("url"), "running": bool(tracker and tracker.running),
        "follow": bool(tracker and tracker.follow), "source": sim.camera_source, "template": bool(tracker and tracker.matcher),
        "calibration": None if not cal else {k: cal.get(k) for k in (
            "time", "rms_checker_px", "rms_markers_px", "checker_corners", "checker_square_mm", "cam_pos_mm",
            "fovy_deg", "px_per_mm_desk", "dist", "markers")},
        "status": tracker.status if tracker else None,
    })


@app.get("/api/topcam/frame.jpg")
def topcam_frame():
    _topcam_cfg()
    with tracker.lock:
        jpeg, t = tracker.last_jpeg, tracker.last_t
    if jpeg is None or time.time() - t > 0.5:      # tracker idle (twin mode): grab on demand
        tracker.grab()
        jpeg = tracker.last_jpeg
    return Response(jpeg, media_type="image/jpeg", headers={"cache-control": "no-store"})


_dmm_box: tuple | None = None
_dmm_stream: topcam.FrameStream | None = None


@app.get("/api/topcam/dmm.jpg")
def topcam_dmm():
    """Crop of the multimeter as the top cam sees it (fresh frame). No dedicated meter camera: the AI reads this."""
    global _dmm_box, _dmm_stream
    c = _topcam_cfg()
    # MJPEG stream (fast, for timeline recording); single snapshot if the camera has no stream
    url = c.get("video_url") or c["url"].replace("/shot.jpg", "/video")
    if _dmm_stream is None or _dmm_stream.url != url:
        _dmm_stream = topcam.FrameStream(url)
    img = _dmm_stream.latest()
    if img is None:
        img = tracker.grab()
    box = topcam.find_dmm(img) or _dmm_box       # an arm passing over the meter: keep the last place
    if box is None:
        raise HTTPException(404, "multimeter not in the top camera view (no orange holster found)")
    _dmm_box = box
    ok, buf = cv2.imencode(".jpg", topcam.dmm_crop(img, box), [cv2.IMWRITE_JPEG_QUALITY, 88])
    return Response(buf.tobytes(), media_type="image/jpeg", headers={"cache-control": "no-store", "x-box": ",".join(map(str, box))})


@app.post("/api/topcam/calibrate")
async def topcam_calibrate():
    """Grab a frame, calibrate lens + camera pose + marker layout from the desk, save, reload the scene."""
    _topcam_cfg()
    bid = sim.cfg["bench"]["id"]
    prev = json.loads(topcam.calib_path(bid).read_text()) if topcam.calib_path(bid).exists() else None
    cal, err = None, "no frame"
    for _ in range(3):      # best of a few frames (a hand or a shadow can spoil one)
        img = await asyncio.to_thread(tracker.grab)
        try:
            c = await asyncio.to_thread(topcam.calibrate, img, sim.meta["fixture"], 25.0, prev, False,
                                        sim.cfg["cameras"]["overview"]["real"].get("height_mm"))
        except ValueError as e:
            err = str(e)
            continue
        score = c["checker_corners"] + 10 * sum(not m.get("inferred") and not m.get("from_previous") for m in c["markers"])
        if cal is None or score > cal[0]:
            cal = (score, c)
    if cal is None:
        return {"ok": False, "error": err}
    cal = cal[1]
    topcam.calib_path(bid).write_text(json.dumps(cal, indent=1))
    await asyncio.to_thread(sim.load_bench, bid)       # re-reads the yaml + calibration: markers + camera pose
    tracker.reload()
    return _jsonable({"ok": True, **{k: v for k, v in cal.items() if k not in ("R", "t", "K")}})


class SourceReq(BaseModel):
    source: Literal["twin", "real"]


@app.post("/api/topcam/source")
async def topcam_source(req: SourceReq):
    """Switch the overview camera between the rendered twin and the real top camera. Real: the frames feed the
    vision pipeline and the live tracker moves the twin's board to where the real one lies. Twin: pure simulation,
    the board goes back to its configured placement."""
    _topcam_cfg()
    if req.source == "real" and tracker.cal is None:
        return {"ok": False, "error": "calibrate the top camera first (Settings > Top camera)"}
    if active_skills:
        return {"ok": False, "error": "wait for the current robot skill to finish"}
    sim.camera_source = req.source
    if req.source == "real":
        img = await asyncio.to_thread(tracker.grab)           # first sync right away, don't wait for the thread
        st = await asyncio.to_thread(tracker.process, img)
    else:
        await asyncio.to_thread(sim.reset_board_pose)
        st = None
    sim.log("scene", f"overview camera -> {req.source}")
    return _jsonable({"ok": True, "source": sim.camera_source, "status": st})


@app.post("/api/topcam/sync")
async def topcam_sync():
    """One real frame -> twin update now (board pose), whatever the source."""
    _topcam_cfg()
    img = await asyncio.to_thread(tracker.grab)
    st = await asyncio.to_thread(tracker.process, img)
    if st.get("board") and sim.camera_source != "real":
        b = st["board"]
        st["applied"] = sim.set_board_pose_fixture(b["cx_mm"], b["cy_mm"], b["yaw_deg"])
    return _jsonable({"ok": st.get("state") == "ok", "status": st})


class FollowReq(BaseModel):
    on: bool


@app.post("/api/topcam/follow")
def topcam_follow(req: FollowReq):
    _topcam_cfg()
    tracker.follow = req.on
    return {"ok": True, "follow": tracker.follow}


class UrlReq(BaseModel):
    url: str


@app.post("/api/topcam/url")
def topcam_url(req: UrlReq):
    """Point the top camera at a new address (IP Webcam: http://<phone ip>:8080/shot.jpg); saved per bench."""
    c = _topcam_cfg()
    url = req.url.strip()
    if url and "://" not in url:
        url = f"http://{url}"
    if url and not url.rstrip("/").endswith(".jpg"):   # bare host[:port] -> IP Webcam snapshot
        url = url.rstrip("/") + ("" if ":" in url.split("://", 1)[1] else ":8080") + "/shot.jpg"
    try:
        img = topcam.fetch(url, timeout=4)
        size = [int(img.shape[1]), int(img.shape[0])]
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "url": url, "error": f"no picture from {url}: {e}"}
    topcam.url_path(sim.cfg["bench"]["id"]).write_text(url + "\n")
    c["url"] = url
    return {"ok": True, "url": url, "size": size}


class TemplateReq(BaseModel):
    corners_mm: list[list[float]] | None = None   # board BL, BR, TR, TL in fixture mm (default: last tracked pose)


@app.post("/api/topcam/template")
async def topcam_template(req: TemplateReq):
    """(Re)capture the board's top-view template from the live frame (board must be at a known pose)."""
    _topcam_cfg()
    corners = req.corners_mm or (tracker.status.get("board") or {}).get("corners_mm")
    if not corners or tracker.cal is None:
        raise HTTPException(409, "need a calibration and the board corners (or a tracked board)")
    img = await asyncio.to_thread(tracker.grab)
    tmpl = topcam.make_template(img, tracker.cal, tracker.board_z_mm(), np.array(corners), tuple(sim.board["size"]))
    p = topcam.template_path(sim.board["id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    import cv2
    cv2.imwrite(str(p), tmpl)
    tracker.reload()
    return {"ok": True, "path": str(p)}


@app.get("/api/aruco/{marker_id}.png")
def aruco(marker_id: int):
    return Response(vision.marker_png(marker_id), media_type="image/png")


# ------------------------------------------------------------------ live stream
@app.websocket("/ws/presentation")
async def presentation_clock(websocket: WebSocket):
    await websocket.accept()
    sim.presentation_viewers += 1
    try:
        # The browser closes this socket on slide exit, completion or tab close.
        await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        sim.presentation_viewers -= 1


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    version = -1
    stream_dt = 1 / sim.cfg["sim"]["stream_hz"]
    state_every = max(1, int(sim.cfg["sim"]["stream_hz"] / sim.cfg["sim"]["state_hz"]))
    k = 0
    try:
        while True:
            if sim.scene_version != version:
                version = sim.scene_version
                await websocket.send_text(json.dumps({"type": "scene", "scene": _jsonable(sim.meta)}))
            await websocket.send_bytes(sim.pose_frame())
            if k % state_every == 0:
                await websocket.send_text(json.dumps(_jsonable(sim.snapshot())))
            k += 1
            await asyncio.sleep(stream_dt)
    except (WebSocketDisconnect, RuntimeError):
        pass
