"""Web UI: camera feeds with overlays, arm state, click-to-table, and the live MCP tool-call timeline."""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

import anyio
import cv2
import httpx
import numpy as np
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse

from kiara.arm.client import ArmClient, ArmError
from kiara.camera.client import CameraClient
from kiara.detection.color_objects import find_color_blobs
from kiara.detection.dark_objects import draw
from kiara.mapping.table_homography import TableMapping
from kiara.camcal import intrinsics
from kiara.markers import teach
from kiara.config.settings import ACCEL_PER_SPEED, DATA_DIR, MAX_SPEED, PARK, SPEED, Pose
from kiara.manipulation import pick_place
from kiara.markers.grid import Grid, WorldView, draw as draw_grid, draw_targets, world_view
from kiara.toolcalls.recorder import RECORDER

STATIC = Path(__file__).parent / "static"
UI_WIDTH = 960
router = APIRouter()
_arm, _cam = ArmClient(), CameraClient()


@router.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


# What the last world frame was cut to, so a click on the displayed image maps back to full-frame pixels.
_world: dict = {"box": None, "flat": None, "size": None, "view": None}


# The teach tab works from marker positions found once, with a clear view of the table: while the arm and a hand
# reach over the markers, live detection loses some of them and the overlay would jump about. Any world frame that
# shows every marker stores them when nothing is stored yet; the file keeps them across a restart of this server.
LOCK_FILE = DATA_DIR / "world_lock.json"
_locked: dict = {"view": None, "loaded": False}


def _lock_get() -> WorldView | None:
    if not _locked["loaded"]:
        _locked["loaded"] = True
        if LOCK_FILE.exists():
            d = json.loads(LOCK_FILE.read_text())
            _locked["view"] = WorldView(np.array(d["H"]), np.array(d["poly"]), tuple(d["box"]), d["markers"])
    return _locked["view"]


def _lock_set(view: WorldView | None) -> None:
    _locked.update(view=view, loaded=True)
    if view is None:
        LOCK_FILE.unlink(missing_ok=True)
    else:
        LOCK_FILE.parent.mkdir(exist_ok=True)
        LOCK_FILE.write_text(json.dumps({"H": view.H.tolist(), "poly": view.poly.tolist(), "box": list(view.box),
                                         "markers": view.markers}))


def _frame(role: str, overlay: bool, grid: bool, roi: bool, chess: bool, target: str = "", lock: bool = False) -> bytes:
    img = _cam.grab(role)
    table = Grid.load() if role == "world" else None
    view = world_view(img, table) if table else None
    if role == "world":
        _world["live_markers"] = view.markers if view else []
        if _lock_get() is None and view and len(view.markers) == len(table.markers):
            _lock_set(view)
        if lock:
            view = _lock_get() or view
    out = img
    if chess:
        out = intrinsics.draw_preview(out, role)
    if overlay:
        blobs = find_color_blobs(img, "green", table_only=(role == "world"))
        if roi and view:
            blobs = [b for b in blobs if view.inside(b.u, b.v)]
        out = draw(out, blobs)
    if role == "world" and grid:
        mapping = TableMapping.load()
        if mapping:
            out = mapping.draw_grid(out)
        elif view:  # not tied to the arm yet: show the marker grid
            out = draw_grid(out, table, None, H=view.H)
    if role == "world" and target and view:
        out = draw_targets(out, table, view, target)
    if role == "world":
        flat = None
        if roi and view:  # the work area from straight above, filling the picture
            out, flat = view.rectify(out, UI_WIDTH)
        _world.update(box=(0, 0, img.shape[1], img.shape[0]), flat=flat, size=(img.shape[1], img.shape[0]), view=view)
    if out.shape[1] > UI_WIDTH:  # display copy; the page maps clicks back with the frame's aspect, not its size
        out = cv2.resize(out, (UI_WIDTH, round(out.shape[0] * UI_WIDTH / out.shape[1])), interpolation=cv2.INTER_AREA)
    ok, jpg = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return jpg.tobytes()


@router.get("/ui/frame/{role}.jpg")
async def frame(role: str, overlay: int = 1, grid: int = 1, roi: int = 0, chess: int = 0, target: str = "",
                lock: int = 0) -> Response:
    if role not in ("world", "wrist"):
        raise HTTPException(404, "camera is 'world' or 'wrist'")
    data = await anyio.to_thread.run_sync(_frame, role, bool(overlay), bool(grid), bool(roi), bool(chess), target, bool(lock))
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/ui/state")
async def state() -> dict:
    try:
        s = await anyio.to_thread.run_sync(_arm.state)
    except (ArmError, OSError) as e:
        return {"error": str(e)}
    mapping = TableMapping.load()
    return {"pose": s["pose"], "gripper": s["gripper"], "torque_enabled": s["torque_enabled"],
            "joints": s["joints"], "calibrated": bool(mapping),
            "calibration": {k: mapping.meta.get(k) for k in ("n_points", "residual_mm_mean", "leave_one_out_mm_mean")}
            if mapping else None}


def _click(u: float, v: float, w: int, h: int) -> tuple[float, float] | None:
    """A click at (u, v) on the displayed world image of size (w, h) as a full-frame pixel."""
    if not _world["box"] or w <= 0 or h <= 0:
        return None
    if _world.get("flat") is not None:  # the picture shown is the flattened work area: undo that
        wide = UI_WIDTH  # rectify() made it this wide; the page may show it scaled
        p = cv2.perspectiveTransform(np.array([[[u * wide / w, v * wide / w]]], np.float64),
                                     np.linalg.inv(_world["flat"]))[0, 0]
        return float(p[0]), float(p[1])
    x0, y0, x1, y1 = _world["box"]
    return x0 + u * (x1 - x0) / w, y0 + v * (y1 - y0) / h


@router.get("/ui/pixel")
def pixel(u: float, v: float, w: int, h: int) -> dict:
    """A click on the displayed world image -> grid and arm table coordinates."""
    at = _click(u, v, w, h)
    if at is None:
        return {"calibrated": False}
    fu, fv = at
    out: dict = {"calibrated": False, "pixel": [round(fu, 1), round(fv, 1)]}
    if _world["view"]:
        out["grid"] = [round(c, 4) for c in _world["view"].to_grid(fu, fv)]
    mapping = TableMapping.load()
    if mapping:
        x, y = mapping.pixel_to_table(fu, fv, _world["size"])
        out |= {"calibrated": True, "x": round(x, 4), "y": round(y, 4)}
    return out


_driving = threading.Lock()  # one drive at a time


@router.post("/ui/drive/target")
def drive_target(u: float, v: float, w: int, h: int, z: float = 0.05) -> dict:
    """The table point under a click on the world image, and whether the arm reaches it at height z. Moves nothing."""
    at, mapping = _click(u, v, w, h), TableMapping.load()
    if at is None or mapping is None:
        raise HTTPException(400, "the table mapping is not taught yet (Teach table grid tab)")
    x, y = mapping.pixel_to_table(*at, _world["size"])
    try:
        ok = _arm.can_reach(Pose(x, y, z))
    except (ArmError, OSError, httpx.HTTPError) as e:
        raise HTTPException(400, str(e)) from e
    return {"x": round(x, 4), "y": round(y, 4), "z": z, "reachable": ok}


def _drive(to: Pose) -> dict:
    if not _driving.acquire(blocking=False):
        raise HTTPException(409, "the arm is already driving")
    try:
        log = pick_place.StepLog()
        pick_place.travel(_arm, to, log, "drive")
        pick_place.settle(_arm, to, log, "drive")
        at = _arm.state()["pose"]["position"]
        return {"target": [to.x, to.y, to.z], "at": [round(at[k], 4) for k in "xyz"], "moves": len(log.steps),
                "off_mm": round(1000 * ((at["x"] - to.x) ** 2 + (at["y"] - to.y) ** 2) ** 0.5, 1)}
    finally:
        _driving.release()


@router.post("/ui/drive/go")
def drive_go(x: float, y: float, z: float = 0.05) -> dict:
    """Drive the tool point to (x, y) at height z with a vertical gripper: up, across, down. The person pressed
    the button for this move."""
    return _run(_drive, Pose(x, y, z))


@router.get("/ui/speed")
def speed() -> dict:
    return {"speed": pick_place.travel_speed, "accel": round(pick_place.travel_speed * ACCEL_PER_SPEED),
            "min": SPEED, "max": MAX_SPEED}


@router.post("/ui/speed")
def set_speed(value: int) -> dict:
    """Servo speed of the legs well above the table, for the Drive tab and the chat's pick and place alike."""
    _run(pick_place.set_travel_speed, value)
    return speed()


@router.post("/ui/drive/park")
def drive_park() -> dict:
    return _run(_drive, PARK)


def _run(fn, *args):
    """Run a teaching / calibration step; its refusals and arm errors become a 400 with the reason."""
    try:
        return fn(*args)
    except (ValueError, ArmError, OSError, RuntimeError, httpx.HTTPError) as e:
        raise HTTPException(400, str(e)) from e


@router.get("/ui/teach")
def teach_status() -> dict:
    out = teach.status()
    out["markers_in_view"] = _world.get("live_markers", [])
    out["locked"] = _lock_get() is not None
    out["ui_version"] = (STATIC / "index.html").stat().st_mtime_ns
    return out


@router.post("/ui/teach/relock")
def teach_relock() -> dict:
    """Forget the stored marker positions; the next world frame that shows every marker stores them again."""
    _lock_set(None)
    return {"locked": False}


@router.post("/ui/teach/grid")
def teach_grid(reset: int = 0) -> dict:
    r = _run(teach.measure_grid, bool(reset))
    _lock_set(None)
    return r


@router.post("/ui/teach/board")
def teach_board() -> dict:
    return _run(teach.measure_board)


@router.post("/ui/teach/camera")
def teach_camera(square_mm: float = 25.0) -> dict:
    return _run(teach.measure_camera, square_mm)


@router.post("/ui/teach/touch")
def teach_touch(target: str) -> dict:
    return _run(teach.touch, target)


@router.post("/ui/teach/skip")
def teach_skip(target: str, skipped: int = 1) -> dict:
    return _run(teach.skip, target, bool(skipped))


@router.post("/ui/teach/fit")
def teach_fit() -> dict:
    view = _lock_get()  # the markers may be hidden by the arm right now: use their stored positions
    return _run(teach.fit, view.H if view else None)


@router.post("/ui/teach/clear")
def teach_clear() -> dict:
    return _run(teach.clear)


@router.post("/ui/teach/point")
def teach_point(name: str, remove: int = 0) -> dict:
    return _run(teach.remove_point if remove else teach.add_point, name)


@router.post("/ui/torque")
def torque(enabled: int) -> dict:
    """Hold (1) or release (0) all motors. Releasing lets the arm fall: the page asks before sending 0."""
    return _run(_arm.torque, bool(enabled))


def _camera_role(role: str) -> str:
    if role not in ("world", "wrist"):
        raise HTTPException(404, "camera is 'world' or 'wrist'")
    return role


@router.get("/ui/camcal/{role}")
def camcal_status(role: str) -> dict:
    return intrinsics.status(_camera_role(role))


@router.post("/ui/camcal/{role}/capture")
def camcal_capture(role: str) -> dict:
    return _run(lambda: intrinsics.capture(_camera_role(role), _cam.grab(role)))


@router.post("/ui/camcal/{role}/calibrate")
def camcal_calibrate(role: str, square_mm: float = 25.0) -> dict:
    r = _run(intrinsics.calibrate, _camera_role(role), square_mm / 1000)
    return {k: r[k] for k in ("camera", "n_views", "rms_px", "fx", "fy", "hfov_deg", "coverage", "per_view_px")}


@router.post("/ui/camcal/{role}/clear")
def camcal_clear(role: str) -> dict:
    return intrinsics.clear(_camera_role(role))


@router.get("/ui/calls")
def calls() -> list[dict]:
    return list(RECORDER.recent)


@router.get("/ui/events")
async def events(request: Request) -> StreamingResponse:
    q = RECORDER.subscribe()

    async def stream():
        try:
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(ev, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            RECORDER.unsubscribe(q)

    return StreamingResponse(stream(), media_type="text/event-stream")
