# AGENTS.md — kiara-norma-core

Rules for every agent (and person) working in this repo. Read fully before changing code or moving the arm.

## What this repo is

Hackathon workspace for a Norma-Core **ElRobot follower arm** (7+1 DoF, 8× Feetech ST3215 12 V, bus serial `5B3E090139`, port `/dev/cu.usbmodem5B3E0901391`) with a **world camera** and a **wrist camera**. Goal: pixel → arm coordinates, MuJoCo scene with the real cameras, and chat control of the arm over MCP with a UI. The phased plan is [docs/PLAN.md](docs/PLAN.md).

## Working rules

1. **Commit at least every 10 minutes** of work, and after every meaningful step (a script working, a calibration result, a doc update). Push to `origin main` each time. Use `scripts/checkpoint.sh "<what changed>"`. It logs, commits and pushes in one go.
2. **Log progress with timestamps.** Every step goes into [docs/progress-log.md](docs/progress-log.md) with an ISO UTC timestamp. Record the phase, what was done, the arm pose or camera/marker placement involved, the result (numbers, errors), and the commit. `checkpoint.sh` appends a line for you. Add detail by hand when there's something worth recording (measurements, reprojection errors, photos in `docs/img/`).
3. **Document everything in `docs/`.** How-tos and results go in `docs/` (for example [docs/calibration.md](docs/calibration.md)). Keep [docs/PLAN.md](docs/PLAN.md) phase checkboxes up to date.
4. Commit calibration outputs (`calibration/*.yaml`) and the captured images used to compute them (`data/calib/…`, if small). Never commit `vendor/`, `station_data/`, `logs/` or secrets.

## Safety rules for moving the arm

Taken from upstream `elrobot-ik-api/AGENTS.md`. They apply to scripts, MCP tools and chat.

1. **Solve first, execute second.** `move-to` with `execute: false`. Check `reachable`, `collision` and `motor_steps`. Execute only when the user asked for the move.
2. **Slow first moves:** `speed: 200, accel: 10`. The last 3 cm above the table always run at that. Legs higher up run at the speed set in the console (default 400 / 20; the user asked for up to 1200 on 2026-12-05, acceleration is speed / 20). Never above `speed 1200 / accel 60` from our tools.
3. **Read the current pose** (`GET /api/v1/arms`) before any move.
4. Collision checks know the arm and the table only. Approach objects from a pre-pose 3–5 cm away and never sweep straight through the scene.
5. `stalled`: stop and look at a camera image. `timeout` or `unknown`: re-read `/arms` before doing anything else.
6. **Releasing torque drops the arm.** Only do it when the user asks and the arm is supported.
7. **One command at a time.** The newest command interrupts the previous one, so don't loop commands.
8. **Drive the follower only.**
9. **Never calibrate servos or write EEPROM from code.** Calibration is done in the Station web UI.
10. A person stays at the 12 V power switch during any execute.
11. **Every command must write all 8 motors.** The IK service enables torque only on the motors a command writes, and each command first drops torque on the whole bus (seen 2026-12-05). A gripper-only command (`POST /gripper`, upstream MCP `set_gripper`) therefore lets the arm go limp and fall; an arm move without `gripper` lets the jaws go limp. Go through `kiara.arm.ArmClient`, which sends the jaw opening with every move and does jaw commands as a move to the present pose.

## Running things

| What | Command | Where |
|---|---|---|
| Station (servo + camera driver) | `bash scripts/run-station.sh` | http://localhost:8889 |
| IK / motion API (upstream) | `bash scripts/run-ik.sh` | http://127.0.0.1:8020/docs |
| Our MCP + UI (Phase 6–7) | `bash scripts/run-mcp.sh` | http://127.0.0.1:8030 |
| Checkpoint (log + commit + push) | `bash scripts/checkpoint.sh "msg"` | |

Start them in that order. Each is a long-running process, so give each its own terminal tab.

## Frames and conventions

- **Arm/world frame** (same as elrobot-ik): origin on the base motor's rotation axis at table level. X forward (the way the arm faces at its zero pose), Y left, Z up, metres, radians.
- **Tool point:** centre of the closed jaws' tip edge. `gripper` 0 is closed, 1 is open (50 mm).
- **Vertical gripper:** `rpy {roll: -1.5708, pitch: 0, yaw}`. Reach is about 0.20 m at z 0.05–0.08.
- **Camera frames:** OpenCV convention (x right, y down, z forward). `T_base_cam` maps camera coordinates to the base frame. MuJoCo cameras look down −Z with Y up, so convert when exporting.
- Calibration files: `calibration/{world,wrist}_cam.yaml` (intrinsics), `table_markers.yaml` (measured marker centres), `world_extrinsics.yaml` (`T_base_cam`), `wrist_handeye.yaml` (`T_tool_cam`).
- In use now: `table_grid.yaml` (marker grid + touches), `world_table_homography.yaml` (pixel → arm; with `camera_centre` it also takes a height), `world_camera.yaml` (world camera from one frame of the table). See [docs/calibration.md](docs/calibration.md).
- World camera from a network stream (phone with IP Webcam): `KIARA_WORLD_URL=http://<phone>:8080/shot.jpg`. Calibration belongs to one camera: after switching, run *Camera position from the table* and *Fit and install*.

## Code layout

- `kiara/`: our Python package (uv, Python 3.12). Vision, calibration, sim, MCP server, UI.
- `print/`: printable chessboard and ArUco markers, plus their generators.
- `vendor/norma-core/`: upstream checkout at `v0.1.0-beta.12`, the same tag as Station. Gitignored. Don't edit it.
- Run `uv run pytest` before claiming code works.
