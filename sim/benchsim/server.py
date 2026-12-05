"""FastAPI server: REST for skills/vision/instruments + WebSocket stream of the digital twin.

Run: cd sim && uv run uvicorn benchsim.server:app --port 8765
"""
from __future__ import annotations

import asyncio
import json
import math
from contextlib import asynccontextmanager

import numpy as np
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

from . import instruments, vision
from .boards import list_boards
from .electrical import DMM_MODES
from .scene import list_benches
from .sim import Simulator
from .skills import SkillError, Skills

sim: Simulator | None = None
skills: Skills | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global sim, skills
    sim = Simulator()
    skills = Skills(sim)
    sim.start()
    yield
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
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "bench": req.id, "scene_version": sim.scene_version}


# ------------------------------------------------------------------ device under test (program on the board)
@app.get("/api/dut")
def dut():
    return _jsonable(sim.dut.describe())


class DeployReq(BaseModel):
    code: str
    name: str | None = None


def _dut_ssh() -> dict | None:
    return (sim.cfg.get("dut") or {}).get("ssh")


@app.post("/api/dut/deploy")
async def dut_deploy(req: DeployReq):
    """Put a new program on the board. sim: interpreted (never executed); real: ssh or the operator."""
    def run():
        with sim.lock:
            t = sim.data.time
        return sim.dut.deploy(req.code, req.name, t, sim.mode, _dut_ssh())
    res = await asyncio.to_thread(run)
    sim.log("dut" if res.get("ok") else "dut_error",
            f"deploy v{res.get('version')} ({res.get('deployed')})" if res.get("ok") else f"deploy rejected: {res.get('error')}")
    return _jsonable(res)


@app.post("/api/dut/reset")
async def dut_reset():
    def run():
        with sim.lock:
            t = sim.data.time
        return sim.dut.reset(t, sim.mode, _dut_ssh())
    res = await asyncio.to_thread(run)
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
    for c in sim.ctrl.values():
        if c.traj is not None:
            raise HTTPException(409, "robot is moving")
    off = [req.offset_mm[0] / 1000, req.offset_mm[1] / 1000] if req.offset_mm else None
    await asyncio.to_thread(sim.load, req.id, off, req.yaw_deg)
    return {"ok": True, "board": sim.board["id"], "scene_version": sim.scene_version}


@app.get("/api/board/definition")
def board_definition():
    """Ground-truth layout (sim only - the AI must not use this)."""
    return _jsonable(sim.board)


class ModeReq(BaseModel):
    mode: str


@app.post("/api/mode")
def set_mode(req: ModeReq):
    try:
        sim.set_mode(req.mode)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True, "mode": sim.mode, "hardware": sim.hw.status() if sim.hw else None}


class OverrideReq(BaseModel):
    value: float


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


@app.post("/api/skills/{name}")
async def run_skill(name: str, req: SkillReq):
    if name not in SKILLS:
        raise HTTPException(404, f"unknown skill {name}; available: {sorted(SKILLS)}")
    if sim.estop:
        raise HTTPException(423, "E-stop active")
    fn = getattr(skills, name)
    sim.log("skill", f"{name} {json.dumps(req.args)[:120]}")
    try:
        res = await fn(**req.args)
    except SkillError as e:
        sim.log("skill_error", f"{name}: {e}")
        return {"ok": False, "error": str(e)}
    except TypeError as e:
        raise HTTPException(400, f"bad args for {name}: {e}") from e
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
        while (t := loop.time() - t0) < seconds:
            try:
                r = await asyncio.to_thread(instruments.read_dmm, scpi, sim.dmm.mode)
            except OSError as e:
                return {"ok": False, "error": str(e)}
            samples.append([round(t, 3), r.get("value")])
            await asyncio.sleep(max(0.0, 1 / hz - (loop.time() - t0 - t)))
        return {"ok": True, "source": "scpi", "mode": sim.dmm.mode, "unit": "Hz" if sim.dmm.mode == "FREQ" else "V", "samples": samples}
    with sim.lock:
        t0 = sim.data.time
    k = 0
    while True:
        with sim.lock:
            t = sim.data.time - t0
            st = sim.instrument_state()["dmm"]
        if t >= k / hz:
            samples.append([round(t, 3), st["value"]])
            k = int(t * hz) + 1
        if t >= seconds or sim.estop:
            break
        await asyncio.sleep(min(0.02, 0.5 / hz))
    return {"ok": True, "source": "sim", "mode": st["mode"], "unit": st["unit"], "update_hz": sim.dmm.update_hz, "samples": samples}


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
        st = sim.instrument_state()[name]
    return {"ok": True, "source": "sim", **_jsonable(st)}


# ------------------------------------------------------------------ vision
class LocateReq(BaseModel):
    image: str
    fovy_deg: float
    px_per_mm: float = 8.0


@app.post("/api/vision/locate_pcb")
async def locate_pcb(req: LocateReq):
    img = vision.decode_image(req.image)
    fx = sim.meta["fixture"]
    plane = (sim.meta["board"]["top_z"] - fx["top_z"]) * 1000
    try:
        res = await asyncio.to_thread(vision.locate_fixture, img, fx, req.fovy_deg, plane, req.px_per_mm)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if res["board"]:
        b = res["board"]
        xy = skills.fixture_to_world(b["cx_mm"], b["cy_mm"])
        sim.set_keepout_from_board({"cx": xy[0], "cy": xy[1], "w": b["w_mm"] / 1000, "h": b["h_mm"] / 1000,
                                    "yaw_deg": b["yaw_deg"] + sim.cfg["fixture"]["yaw_deg"]})
    return {"ok": True, **res}


class PoseRectReq(BaseModel):
    image: str
    fovy_deg: float
    cam_pos: list[float]          # world metres
    cam_rot: list[float]          # 3x3 row-major, columns = camera right / down / forward in world
    center_mm: list[float]
    size_mm: float = 30.0
    px_per_mm: float = 20.0
    height_mm: float = 0.0        # rectify at this height above the board top (feature height)


@app.post("/api/vision/rectify_pose")
async def rectify_pose(req: PoseRectReq):
    fx = sim.cfg["fixture"]
    a = -math.radians(fx["yaw_deg"])
    Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    p = np.array(req.cam_pos) - np.array([fx["pos"][0], fx["pos"][1], sim.meta["fixture"]["top_z"]])
    cam_fx = Rz @ p * 1000
    R = Rz @ np.array(req.cam_rot).reshape(3, 3)
    plane = (sim.meta["board"]["top_z"] - sim.meta["fixture"]["top_z"]) * 1000 + req.height_mm
    img = vision.decode_image(req.image)
    res = await asyncio.to_thread(vision.rectify_with_pose, img, req.fovy_deg, cam_fx, R, plane,
                                  tuple(req.center_mm), req.size_mm, req.px_per_mm)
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


@app.get("/api/aruco/{marker_id}.png")
def aruco(marker_id: int):
    return Response(vision.marker_png(marker_id), media_type="image/png")


# ------------------------------------------------------------------ live stream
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
