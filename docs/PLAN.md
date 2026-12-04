# ElRobot: cameras → arm coordinates → MuJoCo → chat control (phased plan)

## Context

The follower arm is calibrated in NormaCore Station (all 8 motors frozen, bus `5B3E090139`). A world camera is mounted and a wrist camera is on the gripper. Both are "KD-USB Cameras" (same model, told apart by USB unique ID `…0x111…` / `…0x114…`). Goal for the hackathon:

1. Turn a pixel in either camera into a point in the arm's frame (camera intrinsics + extrinsics).
2. Reuse the same parameters to place both cameras in a MuJoCo scene.
3. Let a chat (Claude) drive the arm through MCP, with a small UI that shows the camera feeds and every tool call.
4. Work in commits every ~10 min, with a timestamped progress log in `docs/`.

**Key finding:** the norma-core repo (same tag as our Station, `v0.1.0-beta.12`) already ships `software/station/examples/elrobot-ik-api`. It's an IK + collision-checked motion service for exactly this arm. It has HTTP `/api/v1` plus MCP tools (`list_arms`, `move_to`, `set_gripper`, `set_torque`, `list_cameras`, `get_camera_image`, `health`). Its world frame is: origin on the base yaw axis at table level, X forward, Y left, Z up, tool point = jaw tip centre. We build on it instead of writing IK ourselves. Our own code adds the vision layer, the logging MCP proxy and the UI.

**Camera resolution caveat:** `station.yaml` stores frames at `resize_target: 224` (VP8). Calibrate intrinsics at the exact resolution our tools consume. Phase 0 checks the stored size. If it's 224, raise `resize_target` (e.g. 640) before calibrating and log that change.

## Repo layout (end state)

```
AGENTS.md            rules for agents/people (commit cadence, safety, docs)
CLAUDE.md            "@AGENTS.md" so Claude Code loads it
docs/PLAN.md         this phased plan, phase status ticked as we go
docs/progress-log.md timestamped log: time, phase, what was done, arm/camera position, result, commit
docs/calibration.md  how-to + results (reprojection errors, measurements, photos)
print/               chessboard.pdf, aruco_markers.pdf (+ generator scripts)
calibration/         world_cam.yaml, wrist_cam.yaml, table_markers.yaml, world_extrinsics.yaml, wrist_handeye.yaml
kiara/               Python package (uv, Python 3.12): vision.py, capture.py, calib_*.py, sim/, mcp_server.py, ui/
scripts/             run-station.sh, run-ik.sh, run-mcp.sh, checkpoint.sh
sim/elrobot_scene.xml  MuJoCo scene (arm + table + both cameras)
vendor/norma-core    shallow clone at v0.1.0-beta.12 (gitignored), used to build elrobot-ik
```

## Phase 0: Conventions and plumbing
- Write `AGENTS.md`:
  - **Commit at least every 10 minutes** of work, and after every meaningful step, with a message saying what changed. Push to `origin main`.
  - Every session appends to `docs/progress-log.md` (ISO timestamp, phase, action, arm pose / camera placement, result, commit hash).
  - Copy in the upstream IK safety rules: solve before execute, speed 200 / accel 10 on first moves, follower only, never calibrate from code.
  - Pointers to scripts and calibration files.
- Write `CLAUDE.md` (imports AGENTS.md), `docs/PLAN.md` and `docs/progress-log.md`.
- `scripts/checkpoint.sh "msg"`: appends a timestamped line to the progress log, then runs `git add -A && git commit && git push`. That makes the 10-minute commits one command.
- Shallow-clone norma-core `v0.1.0-beta.12` into `vendor/norma-core`. `uv sync` the elrobot-ik example. Add `scripts/run-ik.sh` (`STATION_URL=ws://localhost:8889/api IK_HOST=127.0.0.1 IK_PORT=8020`).
- Root `pyproject.toml` (uv, py3.12) with opencv-contrib-python, numpy, mujoco, mcp, fastapi, uvicorn, httpx, pyyaml.
- Smoke test (Station running): `GET /health` and `GET /arms` (follower, `calibrated: true`), then a solve-only `move-to`. Run **one** slow execute near home only after you confirm.
- `GET /cameras`: record each camera's id, name and size, and identify world vs wrist (cover one lens). Fix `resize_target` if needed.

## Phase 1: Printables (you print; I generate)
- `print/chessboard.pdf`: 9×6 inner corners (10×7 squares), 25 mm squares, plus a 100 mm scale bar. It fits A4 and Letter. Print at **100% / Actual size**, check the scale bar with a ruler, and glue it flat to cardboard or foam board.
- `print/aruco_markers.pdf`: `DICT_4X4_50` IDs 0–3, 80 mm black square, with a white border, a centre cross-hair and the ID printed underneath. Two per page.
- Why both: the chessboard gives each camera's intrinsics (focal length, distortion). The ArUco markers tie the world camera to the arm's base frame. Yes, you need the corner tags. A chessboard alone can't tell where the arm is.

## Phase 2: Intrinsics (both cameras)
- `kiara/capture.py`: live preview, press space to save a frame. It reads frames from the IK API `/cameras/{id}/image`, the same source the MCP uses, so the resolution matches.
- Capture 20–30 views per camera: board tilted ±30°, near and far, covering corners and edges of the frame.
- `kiara/calib_intrinsics.py`: `cv2.findChessboardCornersSB` + `calibrateCamera` → `calibration/{world,wrist}_cam.yaml` (K, dist, size, RMS). Target RMS < 0.5 px. Re-shoot views with high per-view error. Save undistorted previews to the docs.

## Phase 3: World camera → arm base frame (pixel ↔ arm XYZ)
- Tape markers 0–3 flat on the table around the workspace (inside about 0.10–0.25 m forward and ±0.20 m sideways, where the arm can reach).
- Measure each marker centre in the arm frame (X forward from the base motor axis, Y left) with a ruler or tape measure. Enter the values in `calibration/table_markers.yaml`. Each marker's 4 corners are then known in 3D at z = 0.
- `kiara/calib_world.py`: detect the markers (16 points) → `solvePnP` (IPPE, then refine) → `T_base_cam` in `world_extrinsics.yaml`. Then report the reprojection error.
- `kiara/vision.py`:
  - `pixel_to_world(cam, u, v, z=0)`: undistort the pixel, form the ray, intersect it with the plane at height z.
  - `world_to_pixel`.
  - `overlay_grid`: draws a 5 cm grid and the base axes on the image. This is the grid you asked for.
- Verify:
  - The grid overlay lines up with the table.
  - Arm touch test: solve, then slowly execute the tool tip to 3 cm above each marker centre. Log the error. Expect ≤ 1–2 cm, which is the IK accuracy limit.

## Phase 4: Wrist camera hand-eye (eye-in-hand)
- Lay the chessboard flat and still in reach. Script ~15 diverse poses through the IK API (solve, then execute slowly, keeping the board in view). At each pose, record `/arms` tool pose plus a wrist image.
- `cv2.calibrateHandEye` (Park) → `T_tool_cam` in `wrist_handeye.yaml`.
- Verify: a wrist-camera detection of marker N, mapped through `T_base_tool · T_tool_cam`, should land within about 1–2 cm of its measured position.

## Phase 5: MuJoCo
- Load the follower URDF (`vendor/norma-core/hardware/elrobot/simulation/`) with MuJoCo, save it as `sim/elrobot_scene.xml`, and add a table plane.
- Add a world camera from `T_base_cam`. It needs MuJoCo's camera convention (looks down −Z, Y up) and `fovy = 2·atan(h/2/fy)`. Add a wrist camera from `T_tool_cam` inside the gripper body.
- `kiara/sim/check.py`: read real joint angles from `/arms`, set qpos, render both sim cameras, and alpha-blend over the real frames. Edges should line up. Save the comparison image to the docs.

## Phase 6: MCP for chat control
- `kiara/mcp_server.py`: one MCP server, `kiara-arm` (Streamable HTTP, `127.0.0.1:8030/mcp`). It proxies the elrobot-ik tools over HTTP and adds vision tools:
  - `get_camera_image(world|wrist)`: JPEG with an optional grid/marker overlay.
  - `pixel_to_world(camera, u, v, z)` and `world_to_pixel`.
  - `detect_markers`.
  - `move_to_point(x, y, z, yaw, execute=false)`.
  - `move_to_pixel(u, v, z_above, execute=false)`.
  - `get_arm_state`, `set_gripper`.
- Safety:
  - Execute defaults to false.
  - Speed is clamped (≤ 400 / accel ≤ 20).
  - The workspace box is checked before anything is sent.
  - Serves the upstream AGENTS.md safety text as a resource.
- Every call is logged to `logs/toolcalls.jsonl` (gitignored) and pushed to the UI over SSE.
- Register: `claude mcp add --transport http kiara-arm http://127.0.0.1:8030/mcp`.

## Phase 7: UI (served by the same process, `http://127.0.0.1:8030/`)
- Plain HTML + JS, no build step.
- World and wrist feeds at about 5 fps, with a toggle for the grid/marker overlay.
- Arm pose and gripper panel.
- Live tool-call timeline: time, tool, args, result or error, duration, motion status.
- Click on the world image to show the arm XYZ (z = 0) and draw it as a marker. That's a debugging aid. It does **not** move the arm.

## Phase 8: Demo
- In chat, for example "what's on the table?" or "move above the red block": Claude calls `get_camera_image` → finds the pixel → `pixel_to_world` → `move_to_point` (solve, then execute after you confirm). Record the session in the progress log.

## Verification (per phase, logged in docs/progress-log.md)
- P0: `curl /api/v1/health` and `/arms` OK; a solve-only move returns `reachable`.
- P2: RMS < 0.5 px per camera; undistorted preview has straight lines.
- P3: marker reprojection < 2 px; grid overlay aligned; touch-test errors logged.
- P4: hand-eye cross-check ≤ 2 cm.
- P5: sim/real overlay image aligned.
- P6/P7: `claude mcp list` shows kiara-arm. In a fresh chat, `get_camera_image` and a solve-only move work, and each appears in the UI timeline.
- Unit tests (`uv run pytest`) for `pixel_to_world`/`world_to_pixel` round-trip and for the MuJoCo camera-pose conversion, on synthetic cameras.

## What you do physically (summary)
1. Print both PDFs at 100%, check the scale bar, and mount the chessboard flat.
2. Hold or move the chessboard in front of each camera during Phase 2.
3. Tape the 4 markers to the table and measure their centres from the base axis (Phase 3).
4. Stay at the power switch during any `execute` move.
