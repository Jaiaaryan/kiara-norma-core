"""kiara-arm MCP server: chat control of the ElRobot follower with vision.

Tools wrap the elrobot-ik HTTP API (through kiara.arm) plus our camera, detection, mapping and
pick/place code. Every call is recorded (kiara.toolcalls) so the UI can show it live.
"""

from __future__ import annotations

import base64
import functools
import inspect
import json
from typing import Any, Literal

import anyio
import cv2
from mcp import types
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from kiara.arm.client import ArmClient, ArmError
from kiara.camera.client import CameraClient
from kiara.config.settings import PARK, READY, REPO_ROOT, Pose
from kiara.detection.color_objects import COLORS, find_color_blobs
from kiara.detection import pins
from kiara.detection.dark_objects import draw, find_dark_blobs
from kiara.manipulation import pick_place
from kiara.mapping.table_homography import TableMapping
from kiara.markers.grid import world_view
from kiara.toolcalls.recorder import RECORDER

INSTRUCTIONS = """You drive one ElRobot follower arm (7+1 DoF) on a white table, with a world camera that sees the
table and a wrist camera on the gripper.

Frame: metres, origin on the base motor axis at table level, X forward, Y left, Z up. The tool point is the jaw tip
edge; the gripper always points straight down here; yaw turns the jaws (0 = they open along X).
Reach with a vertical gripper: table points x 0.12-0.225, |y| <= 0.12 (less at the far corners).

Workflow: call look('world') to see the table (objects are listed with pixel and, when calibrated, table x/y),
then decide. Moves are solve-only unless execute=true: solve first, execute when the user asked for motion.
pick(x, y) and place(x, y) run complete, checked top-down sequences. home() returns to the ready pose; park()
swings the arm aside so the world camera sees the whole table.
Things above the table (the top of an object, a board's pads and pins): pass their height, or the point comes
out where the line of sight meets the table. look_top(x, y, size_mm, height_mm) shows that plane from straight above
with a millimetre grid in arm coordinates; read the contact's x, y off it, then snap_to_pin refines it to the pad,
pin or hole centre.
Safety: one command at a time and wait for its result; on status 'stalled' or an error, stop and look at a camera
before doing anything else; never retry a failed move in a loop. Tell the user what you are about to move."""

_arm = ArmClient()
LOOK_WIDTH = 1280
_cam = CameraClient()


def _detect(img, color: str):
    """World-camera objects; when the marker grid is known, only those inside its work area."""
    blobs = find_dark_blobs(img) if color == "dark" else find_color_blobs(img, color, table_only=True)
    view = world_view(img)
    return [b for b in blobs if view.inside(b.u, b.v)] if view else blobs


def _need_mapping(height: float = 0.0) -> TableMapping:
    m = TableMapping.load()  # read each time: the mapping is re-taught while this server runs
    if not m:
        raise ArmError("not_calibrated", "no calibration/world_table_homography.yaml yet")
    if height and not m.height_aware:
        raise ArmError("not_calibrated", "the mapping holds at table level only: run 'Camera position from the "
                                         "table' and 'Fit and install' in the Teach tab")
    return m


def _top(x: float, y: float, size_mm: float, height_mm: float):
    m = _need_mapping(height_mm)
    img = _cam.grab("world")
    return m.top_view(img, x, y, min(max(size_mm, 10.0), 200.0) / 1000, height_mm / 1000), img, m


def recorded(fn):
    """Run a sync tool body in a worker thread, record the call, turn ArmError into a tool error."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        bound = sig.bind(*args, **kwargs)
        bound.apply_defaults()
        call = RECORDER.start(fn.__name__, dict(bound.arguments))
        try:
            result = await anyio.to_thread.run_sync(functools.partial(fn, *args, **kwargs))
        except ArmError as e:
            RECORDER.finish(call, error=f"{e.code}: {e.detail}")
            raise ToolError(json.dumps({"error": e.code, "detail": e.detail})) from e
        except Exception as e:  # noqa: BLE001 - surface anything else as a tool error too
            RECORDER.finish(call, error=repr(e))
            raise ToolError(repr(e)) from e
        RECORDER.finish(call, result=result if not isinstance(result, list) else "<image + text>")
        return result

    return wrapper


def _pose_summary(state: dict) -> dict:
    return {"pose": state["pose"], "gripper": state["gripper"], "torque_enabled": state["torque_enabled"],
            "motor_steps": [j["steps"] for j in state["joints"]]}


def build_mcp() -> MCPServer:
    mcp = MCPServer("kiara-arm", instructions=INSTRUCTIONS)

    @mcp.tool(description="Current tool point pose, gripper opening (0 closed..1 open), torque and motor steps.")
    @recorded
    def arm_state() -> dict[str, Any]:
        return _pose_summary(_arm.state())

    @mcp.tool(structured_output=False, description=(
        "Newest frame from 'world' or 'wrist' camera, annotated with detected objects (and the table grid for "
        "the world camera when calibrated). Also returns a text list of objects: pixel and table x/y."))
    @recorded
    def look(camera: Literal["world", "wrist"] = "world", color: str = "green") -> list:
        _mapping = TableMapping.load()  # read each time: the mapping is re-taught while this server runs
        img = _cam.grab(camera)
        if camera == "world":
            blobs = _detect(img, color)
        else:  # the wrist camera rarely sees a table edge, so no table mask
            blobs = find_dark_blobs(img) if color == "dark" else find_color_blobs(img, color)
        out = draw(img, blobs)
        objects = []
        for b in blobs:
            o = {"pixel": [round(b.u, 1), round(b.v, 1)], "area_px": int(b.area)}
            if camera == "world" and _mapping:
                x, y = _mapping.pixel_to_table(b.u, b.v, (img.shape[1], img.shape[0]))
                o["table_xy"] = [round(x, 3), round(y, 3)]
            objects.append(o)
        if camera == "world" and _mapping:
            out = _mapping.draw_grid(out)
        if out.shape[1] > LOOK_WIDTH:  # image for the chat is scaled down; pixels in the text stay full-frame
            out = cv2.resize(out, (LOOK_WIDTH, round(out.shape[0] * LOOK_WIDTH / out.shape[1])),
                             interpolation=cv2.INTER_AREA)
        ok, jpg = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 85])
        text = json.dumps({"camera": camera, "frame_size": [img.shape[1], img.shape[0]],
                           "image_scale": round(out.shape[1] / img.shape[1], 4), "color": color,
                           "calibrated": bool(_mapping), "objects": objects})
        return [types.ImageContent(type="image", data=base64.b64encode(jpg.tobytes()).decode(), mime_type="image/jpeg"),
                types.TextContent(type="text", text=text)]

    @mcp.tool(description=f"Objects of a colour ({', '.join(COLORS)} or 'dark') on the table in the world camera, "
                          "with table x/y when the camera is calibrated.")
    @recorded
    def find_objects(color: str = "green") -> dict[str, Any]:
        _mapping = TableMapping.load()
        img = _cam.grab("world")
        res = []
        for b in _detect(img, color):
            o = {"pixel": [round(b.u, 1), round(b.v, 1)], "area_px": int(b.area)}
            if _mapping:
                o["table_xy"] = [round(c, 3) for c in _mapping.pixel_to_table(b.u, b.v, (img.shape[1], img.shape[0]))]
            res.append(o)
        return {"calibrated": bool(_mapping), "objects": res}

    @mcp.tool(description="ArUco table markers (DICT_4X4_50, 80 mm) in the world camera: pixel centres now, and their "
                          "arm-frame x/y estimated in calibration/table_tags.yaml (if registered).")
    @recorded
    def find_markers() -> dict[str, Any]:
        from kiara.markers.table_tags import detect
        import yaml
        img = _cam.grab("world")
        dets = detect(img)
        tags_file = REPO_ROOT / "calibration" / "table_tags.yaml"
        known = yaml.safe_load(tags_file.read_text()).get("markers_arm_xy", {}) if tags_file.exists() else {}
        return {"frame_size": [img.shape[1], img.shape[0]],
                "markers": {i: {"pixel": [round(float(v), 1) for v in c.mean(0)], "arm_xy_estimate": known.get(i)}
                            for i, c in sorted(dets.items())}}

    @mcp.tool(description="World-camera pixel (u, v) -> point (x, y) in metres. height = how far above the table "
                          "the thing seen at that pixel is (0 = on the table). Needs the table calibration.")
    @recorded
    def pixel_to_table(u: float, v: float, height: float = 0.0) -> dict[str, Any]:
        x, y = _need_mapping(height).pixel_to_table(u, v, z=height)
        return {"x": round(x, 4), "y": round(y, 4), "height": height}

    @mcp.tool(structured_output=False, description=(
        "The square of side size_mm around arm point (x, y) on the plane height_mm above the table (a board's top "
        "surface), seen from straight above in the world camera, with a grid labelled in arm millimetres: x along "
        "the left edge growing upwards, y along the top edge growing to the left. Also lists pad-like features "
        "(bright metal, dark holes) with arm x, y in metres. camera_px_per_mm says how fine the camera really sees."))
    @recorded
    def look_top(x: float, y: float, size_mm: float = 60.0, height_mm: float = 0.0) -> list:
        view, img, m = _top(x, y, size_mm, height_mm)
        ok, jpg = cv2.imencode(".jpg", pins.draw_grid(view), [cv2.IMWRITE_JPEG_QUALITY, 90])
        a, b = m.table_to_pixels([[x, y], [x + 0.01, y]], (img.shape[1], img.shape[0]), height_mm / 1000)
        text = json.dumps({"x_mm": [round((view.x_top - size_mm / 1000) * 1000, 1), round(view.x_top * 1000, 1)],
                           "y_mm": [round((view.y_left - size_mm / 1000) * 1000, 1), round(view.y_left * 1000, 1)],
                           "height_mm": height_mm, "camera_px_per_mm": round(float(((a - b) ** 2).sum() ** 0.5) / 10, 2),
                           "features": pins.features(view)})
        return [types.ImageContent(type="image", data=base64.b64encode(jpg.tobytes()).decode(), mime_type="image/jpeg"),
                types.TextContent(type="text", text=text)]

    @mcp.tool(description="Refine a coarse arm point (x, y) on the plane height_mm above the table to the centre of "
                          "the nearest pad, pin or screw head (bright metal) or socket hole (dark) within radius_mm.")
    @recorded
    def snap_to_pin(x: float, y: float, height_mm: float = 0.0, radius_mm: float = 2.0) -> dict[str, Any]:
        view, _, _ = _top(x, y, max(20.0, 4 * radius_mm), height_mm)
        return pins.snap(view, x, y, radius_mm)

    @mcp.tool(description="Vertical-gripper move of the tool point to (x, y, z) with jaw yaw. Solve-only unless "
                          "execute=true. Returns reachability and, when executed, the motion status.")
    @recorded
    def move_to(x: float, y: float, z: float, yaw: float = 0.0, execute: bool = False) -> dict[str, Any]:
        r = _arm.move_to(Pose(x, y, z, yaw), execute=execute)
        return {k: r.get(k) for k in ("reachable", "executed", "pose", "motion")}

    @mcp.tool(description="Open (1) / close (0) the jaws, or anything in between. 'stalled' on a close = gripping.")
    @recorded
    def set_gripper(open: float) -> dict[str, Any]:
        r = _arm.gripper(max(0.0, min(1.0, open)))
        return {"motion": r.get("motion"), "gripper": _arm.state()["gripper"]}

    @mcp.tool(description="Top-down pick of a small object at table point (x, y): open, approach, descend in 1 cm "
                          "steps, close, lift. Returns whether something was gripped.")
    @recorded
    def pick(x: float, y: float, yaw: float = 0.0) -> dict[str, Any]:
        r = pick_place.pick(_arm, x, y, yaw)
        return {"gripped": r["gripped"], "grip": r["grip"], "steps": r["log"]}

    @mcp.tool(description="Put the held object down at table point (x, y), release gently, rise straight up.")
    @recorded
    def place(x: float, y: float, yaw: float = 0.0) -> dict[str, Any]:
        grip = _arm.state()["gripper"]
        r = pick_place.place(_arm, x, y, yaw, grip=grip)
        return {"placed_at": r["state_at_place"]["pose"]["position"], "steps": r["log"]}

    @mcp.tool(description=f"Move to the ready pose above the table ({READY.x}, {READY.y}, {READY.z}).")
    @recorded
    def home() -> dict[str, Any]:
        return {"motion": (pick_place.go_ready(_arm) or {}).get("motion")}

    @mcp.tool(description=f"Swing the arm aside ({PARK.x}, {PARK.y}, {PARK.z}) so the world camera sees the table.")
    @recorded
    def park() -> dict[str, Any]:
        return {"motion": (pick_place.go_park(_arm) or {}).get("motion")}

    @mcp.resource("kiara://agents", name="Repo rules and arm safety (AGENTS.md)", mime_type="text/markdown")
    def agents_md() -> str:
        return (REPO_ROOT / "AGENTS.md").read_text()

    return mcp
