"""Web UI: camera feeds with overlays, arm state, click-to-table, and the live MCP tool-call timeline."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import anyio
import cv2
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse

from kiara.arm.client import ArmClient, ArmError
from kiara.camera.client import CameraClient
from kiara.detection.color_objects import find_color_blobs
from kiara.detection.dark_objects import draw
from kiara.mapping.table_homography import TableMapping
from kiara.markers.grid import Grid, draw as draw_grid
from kiara.markers.table_tags import detect
from kiara.toolcalls.recorder import RECORDER

STATIC = Path(__file__).parent / "static"
UI_WIDTH = 960
router = APIRouter()
_arm, _cam = ArmClient(), CameraClient()


@router.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


def _frame(role: str, overlay: bool) -> bytes:
    img = _cam.grab(role)
    if overlay:
        mapping = TableMapping.load()
        img = draw(img, find_color_blobs(img, "green", table_only=(role == "world")))
        if role == "world" and mapping:
            img = mapping.draw_grid(img)
        elif role == "world" and (grid := Grid.load()) and (dets := detect(img)):
            img = draw_grid(img, grid, dets)  # not tied to the arm yet: show the marker grid
    if img.shape[1] > UI_WIDTH:  # display copy; the page maps clicks back with the frame's aspect, not its size
        img = cv2.resize(img, (UI_WIDTH, round(img.shape[0] * UI_WIDTH / img.shape[1])), interpolation=cv2.INTER_AREA)
    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return jpg.tobytes()


@router.get("/ui/frame/{role}.jpg")
async def frame(role: str, overlay: int = 1) -> Response:
    if role not in ("world", "wrist"):
        raise HTTPException(404, "camera is 'world' or 'wrist'")
    data = await anyio.to_thread.run_sync(_frame, role, bool(overlay))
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


@router.get("/ui/pixel")
def pixel(u: float, v: float, w: int, h: int) -> dict:
    mapping = TableMapping.load()
    if not mapping:
        return {"calibrated": False}
    x, y = mapping.pixel_to_table(u, v, (w, h))
    return {"calibrated": True, "x": round(x, 4), "y": round(y, 4)}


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
