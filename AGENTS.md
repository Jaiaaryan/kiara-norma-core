# AGENTS.md: PCB Bench Twin

## Hackathon rules (read first)

- **This is a hackathon project.** Keep things simple and ship. Prefer the smallest change that works.
- **No full unit testing.** Don't build test suites. Verify by running things: a quick script, `npm run typecheck`, the app in the browser, or a headless sim run.
- **Iterate fast.** Hard-code sensible defaults, put tunables in `sim/config/bench.yaml`, and leave a comment instead of building an abstraction.
- Don't commit `.env` (it holds `OPENAI_API_KEY`). Copy `.env.example` to create it.
- Desktop only (no responsive or mobile work).

## What this is

A digital twin of a robotic PCB test bench. Two ElRobot 7-DOF arms with 3D-printed probe grippers measure like a person with two probes: the leader puts the **red** probe on the signal, the follower puts the **black** probe on GND. Both probes feed the DMM and scope CH1 in parallel (BNC-to-banana adapter + stacked patch leads). One top camera (both benches; no wrist, scope or meter cameras) and AI vision locate the points and read the multimeter; the scope is read through its interface. The AI plans *what* to measure (points + measurements); the executor runs a fixed bench procedure (setup instruments → black on GND → red on signal → verify contact → read → lift) and writes a plain-language report.

```
Next.js 16 (repo root, :3000)                     Python sim/robot server (sim/, :8765)
├─ app/page.tsx → components/App.tsx              ├─ benchsim/server.py   FastAPI REST + WebSocket
│  ├─ scene/*      R3F photoreal twin             ├─ benchsim/scene.py    MJCF builder (bench.yaml + board json + ElRobot)
│  ├─ ui/*         ka-ignite style UI             ├─ benchsim/sim.py      MuJoCo physics thread, real-mode mirror
│  └─ lib/executor procedure compiler + runner    ├─ benchsim/kinematics.py  IK + collision model (planning copy)
├─ app/api/ai/*    OpenAI: plan/locate/read/report├─ benchsim/planner.py   RRT-Connect + shortcut, cartesian lines
└─ lib/cameras     top cam: twin offscreen render ├─ benchsim/trajectory.py ruckig time parameterisation
                   or real IP webcam / USB        ├─ benchsim/skills.py   atomic skills (probe = guarded descent)
                                                  ├─ benchsim/vision.py   ArUco/PnP, rectify, grid crops, snap
                                                  ├─ benchsim/topcam.py   real top cam (IP webcam): desk calibration + live board tracking
                                                  ├─ benchsim/electrical.py  red-vs-black signal → DMM / scope (settings, clipping, hum)
                                                  ├─ benchsim/station.py  real mode: joint goals -> NormaCore Station
                                                  ├─ benchsim/armcal.py   teach arm base poses (touch markers)
                                                  ├─ benchsim/hardware.py direct Feetech bridge (fallback)
                                                  ├─ benchsim/instruments.py SCPI (optional)
                                                  └─ tools/make_probe_gripper.py  printable gripper STLs (manifold3d)
```

- The WebSocket streams the scene meta (JSON, on change), body poses as binary float32 at 30 Hz (`[version,t,nbody] + xpos + xquat(wxyz)`), and state JSON at 10 Hz.
- Frames: world = MuJoCo (metres, z up, table top at z=0). The three.js scene sits in a group rotated −90° about X. The **fixture frame** (mm, origin at the plate centre) is what the AI and the skills use.
- Real top camera (hackathon bench, `cameras.overview.real.url`): `topcam.py` calibrates lens + pose + marker layout from the 25 mm checkerboard and the 80 mm ArUco sheets (`POST /api/topcam/calibrate` -> `sim/config/topcam_<bench>.json`, which overrides the overview camera pose and the marker layout). A thread grabs ~3 Hz, SIFT-matches `sim/config/templates/<board>_top.png` and moves the PCB mocap body (`Simulator.set_board_pose_fixture`). Settings -> Top camera; the Overview tile toggles twin / blend / real.
- The top camera is the only camera: the EX330 lies in the top cam's view. `GET /api/topcam/dmm.jpg` finds the orange holster and returns a crop (from the phone's MJPEG `/video` stream while in use). The executor sends it to the fast model (luna, `detail: low`) only when no instrument interface gave a value; switching signals record a timeline from the same crops.
- Simulated cameras are rendered offscreen with the scene's three.js cameras (`components/scene/CameraRigs.tsx`) and go through the same vision pipeline as the real USB cams.
- Without `OPENAI_API_KEY` the sim still runs end-to-end with a demo plan from the sim netlist (`fallbackPlan` in `lib/executor.ts`). Settings → AI → "sim: plan + pin positions from ground truth" does the same with a key configured (tests the robot without vision).
- Probe physics: the probe slides in a sprung collet (`probe_slide`, hall switch at 0.6 mm = contact). While the switch is closed the needle point is pinned by an equality constraint (`<arm>/bite`), because MuJoCo soft contacts let a tilted point creep.
- Electrical truth (sim): a probe is on a pad when its needle point is within the pad radius. Floating inputs give DMM drift + 50 Hz hum, which the executor detects the same way it would on the real bench.

## Commands

```bash
./bench.sh start | stop | restart | rebuild | logs | status   # docker compose (web :3000 + sim :8765)
npm install && (cd sim && uv sync)   # local dev, once
npm run dev                          # web :3000 + sim :8765
npm run typecheck
cd sim && PYTHONPATH=. uv run python -c "..."   # headless sim experiments
# skill clips for the Wiki (public/skills/*.webm, <= 5 s): tools/skill_videos/record.py (twin -> raw), then cut.py (trim + caption)
```

## Git / pushing

- Work is pushed to `https://github.com/Jaiaaryan/kiara-norma-core` (git remote `kiara`), branch `beklein/pcb-bench-twin`. The local branch already tracks it, so `git add -A && git commit && git push` is all it takes.
- Never push to their `main`. This branch has no history in common with `main` (separate project), so don't merge or rebase onto it; a PR would need the project moved into a subfolder first.
- Auth is the `gh` CLI (account `beklein`, push access); no browser needed. Never commit `.env`.

## Real robot (robot/ + NormaCore Station)

- `robot/` is the team's arm workspace (kiara-norma-core `main`), pulled in as a **git subtree**. Update it with `git subtree pull --prefix=robot kiara main` (commit or stash first). Their rules for moving the arm are in `robot/AGENTS.md` (safety section): follow them. Don't run their `scripts/checkpoint.sh` from here (it commits and pushes this whole repo).
- Chain: NormaCore Station (servo driver + calibration UI, `robot/scripts/run-station.sh`, :8889) <- `sim/benchsim/station.py` streams the twin's joint trajectories (30 Hz) and reads the measured joints back. The twin's arm is the same URDF as upstream `elrobot-ik`, so angles map 1:1 through Station's calibrated arcs. The protocol client is vendored in `sim/benchsim/normacore/` (MIT, norma-core v0.1.0-beta.12).
- On this laptop: `./bench.sh start|restart|rebuild` also starts Station (`./bench.sh station start|stop|logs`) when the CH343 servo adapter is plugged in, with `sim/config/station.yaml` (servo buses only, no camera capture), bound to the docker0 address (`http://172.17.0.1:8889`, not the LAN). Servo calibration lives in `robot/station_data` (per machine: a new machine needs Auto Calibrate once in that web UI). Serial access: `tools/99-elrobot-servo.rules` in `/etc/udev/rules.d` (installed here; it also adds `/dev/elrobot-<serial>`).
- Default bench is `hackathon` (docker `BENCH`): the real follower `5B3E090139` + the WiFi top camera (phone, IP Webcam). The top cam's address is set in Settings -> Top camera (saved in `sim/config/topcam_url_<bench>.txt`, overrides `cameras.overview.real.url`).
- Top camera over the USB cable instead of WiFi: phone with USB debugging allowed, IP Webcam running, then `./bench.sh usbcam` (also runs on start/restart/rebuild). It `adb forward`s port 8080 and points the top cam at `http://host.docker.internal:8080/shot.jpg` (native runs: `http://127.0.0.1:8080/shot.jpg`). adb lives in `~/.local/opt/platform-tools`.
- Config: `arms[].hardware.bus` = Station bus serial (arms without one stay twin-only in real mode), `real:` block (url, speed/accel capped 1200/60, `vmax_scale`). Env `STATION_URL` overrides. Docker: the sim reaches Station at `host.docker.internal:8889`.
- UI: Settings -> Real robot (Station buses, connect, torque hold/release, sync) and Arm position (touch desk targets, fit base pose + base yaw scale, or import the kiara console's taught fit). Manual has the torque buttons too. Taught poses: `sim/config/armcal_<bench>.json`.
- Only one program commands an arm: stop the kiara console / `elrobot-ik` before connecting the twin (cameras via `elrobot-ik` are fine).
- No contact sensor on the real probes yet: in real mode a descent to the planned press depth counts as contact; the reading confirms it (floating DMM = miss). Servo-load contact sensing is the next step.
- Test without hardware: `cd sim && PYTHONPATH=. uv run python tools/fake_station.py [--short-base 160]`, then switch to real.

## Real robot through the pin pipeline (sim/pinpipe, `real.driver: pinpipe`)

- Default driver of the hackathon bench (branch `nick-pin-pipeline`). The twin and the agent only give the order; the pipeline does the rest with its own code: Claude finds the described point on the top-camera photo (`find_pin.py`, through the Claude Code CLI `claude -p`, no API key), ArUco markers turn the pixel into table mm (`calibrate_table.py`), a per-arm fit turns that into arm coordinates and holds the tool tip + tool direction (`calibrate_robot.py`), `elrobot_kinematics.py` solves the joint angles from the ElRobot URDF and `robot_control.py` drives the Feetech bus directly. NormaCore Station must not hold the buses.
- Hooks: `sim/benchsim/pinpipe_bridge.py` (bridge + skills `probe`, `retract`, `home`, `reseat`, `check_pair` for the arms it drives), `POST /api/pin/locate` (vision), `lib/executor.ts` `locatePoint` (uses it when `state.hardware.driver === "pinpipe"`). The twin plans nothing for these arms; it mirrors their measured joints. The twin's fixture frame and the pipeline's table frame are tied through the marker centres (fit residual in `hardware.table_fit_rms_mm`).
- Arms: `arms[].hardware.bus` must equal a `usb_serial` in `sim/pinpipe/robots.json` (`python robot_control.py scan` lists them). `rechts` is the leader arm (7.4 V servos). Its motors 2-6 sat across the encoder seam, so their zero point was moved inside the servos on 2026-12-05 (position offset register, values in `robot_calibration_rechts.json` under `servo_zero_shifted`; a Station calibration of that bus from before is stale). Motor 7 has no mechanical stop with the probe holder (`no_stop_motors` in `robots.json`): it keeps the URDF range.
- Calibrate on the machine the arms are plugged into, in `sim/pinpipe/`: `python calibrate_table.py` (once per sheet layout), `python robot_control.py --robot NAME calibrate` (servo stops), `python calibrate_robot.py --robot NAME` (hold the needle vertical twice, then touch the numbered checkerboard corners). Stand-alone test without the twin: `python goto_pin.py "..." --zoom --robot NAME [--dry-run]`.
- Twin side of the pin pipeline: the twin's arm bases come from `table_to_robot_<name>.json` (`pinpipe_bridge.twin_bases`, applied in `armcal.py`; flanges match the pipeline to ~0.1 mm, the twin's probe-holder model still differs from the fitted tool). Without "real: use cameras" the pins come from the twin's board model (top-cam calibration) and the pipeline only drives; with it, `/api/pin/locate` (Claude CLI, native run only, not in docker).
- Docker: the sim container mounts `/dev` (+ cgroup rules for ttyACM/ttyUSB) and `sim/pinpipe`, so it opens both servo adapters itself; `bench.sh` does not start Station while the bench's `real.driver` is `pinpipe`. Arms: `links` = 5B3E090139 = follower, black probe; `rechts` = 5B3D049434 = leader, red probe.
- Checks before a move: only reachability. The desk-height, sideways-descent and other-arm checks (`SAFETY` in `pipeline.py`) are off when the twin drives (real mode, user's decision); stand-alone scripts keep them. No confirm dialogs in the UI. Real mode = real arms + real top camera + vision, sim mode = twin arms + rendered cameras (no twin/real camera toggle). No contact sensor: reaching the planned height counts as contact.
- State on 2026-12-05: both arms are calibrated with the probe holder (files in `sim/pinpipe/`: `robot_calibration_<name>.json` = servo stops, `table_to_robot_<name>.json` = checkerboard touches; leave-one-out error about 8 mm left, 5 mm right) and each drove to a described pin with `goto_pin.py`. They stay valid while arms, sheets and the phone (595 mm above the desk, `camera.py`) are not moved. `npm run typecheck` passes and the sim server starts on the hackathon bench. Not run yet: real mode through the twin (`Real robot` button -> bridge -> pipeline) and both arms moving in one session. The Station bridge, the OpenAI point locating and the top-camera board tracking are still in the tree; with this driver they are not used for real moves.
- Servo level (2026-12-06, measured on both real arms): `robot_control.py` sets the position-loop gains P/D/I = 32/32/8 on torque-on (`GAINS`, written with the EEPROM locked = RAM only, gone after a power cycle). With Station's / factory gains (I = 0) the joints stopped up to 16 steps (left) and 25 steps = 2.2° (right) short of the goal; now 1-3 steps. Side effect: a joint pushed against a mechanical stop or an obstacle winds up and trips the servo's overload protection within ~2 s (status bit 5, motor then holds with 20 % only). Hence: IK keeps 0.10 rad from the joint limits, a blocked move sets goal = present, `overloaded()` / `clear_overload()` exist and every move clears the flag first.
- Needle direction (2026-12-06): `pipeline.probe(cone_deg=...)` (bench yaml `pinpipe.cone_deg: 30`) tries vertical + 10/20/30° x 8 directions and picks the one that keeps this arm's links farthest from the other arm (`_choose_direction`, lowest 20 mm of the needles ignored, 0.3 mm of gap per degree of tilt); the descent runs along the needle. Reseat keeps the current direction. The twin's sim skill uses `motion.max_tilt_deg: 30` and leans away first when the other probe is < 60 mm away.
- Paths: `Elrobot.line()` (Jacobian steps, cannot flip posture like `ik(seed=...)` did near limits) + `robot_control.stream_joints()` (waypoints streamed without stopping). `pipeline.probe` descends and retracts with them; straight within 1-3 mm by encoder.
- Camera self-check of the calibration (`autocal*.py` in `sim/pinpipe`): a vertical needle hides its own tip from the top camera, a needle tilted 25° sideways (`--orient 25,75` left, `25,-75` right) shows it. `autocal_collect.py` drives a grid and photographs, the tip pixel is read off the crop sheets into `labels.json`, `autocal_fit.py` refits (does not write without `--write`). Left arm with tilted needle: 7 mm mean error before, 1.3 mm after the refit (20 labelled photos in `output/autocal_links`, `output/scan_links`; 24 unlabelled in `output/op_links`). NOT applied: the tilted data does not pin the tool offset for the vertical needle the pipeline uses. Open: z. With the left arm the model's table height is about 3-5 mm above the real paper in the centre; servo load / encoder do not show table contact (the printed parts flex first).
- On another PC: `npm ci`, `cd sim && uv sync`, then `BENCH=hackathon npm run dev` (PowerShell: `$env:BENCH = "hackathon"; npm run dev`). The pipeline scripts run in the same environment (`cd sim/pinpipe && uv run python goto_pin.py "..." --zoom --robot links`) or with any Python that has `sim/pinpipe/requirements.txt`. Needed besides: the Claude Code CLI logged in (`claude auth login`), the phone's IP Webcam reachable at the address in `camera.py` (photo size 3264x2448, the app forgets it on restart), both servo adapters plugged in (found by USB serial number, the COM port does not matter).

## Conventions

- Tunables live in `sim/config/bench.yaml`: layout, cameras, arms, motion limits, cables and instruments. Boards live in `sim/boards/*.json` (mm, origin bottom-left).
- Python: `uv`, Python 3.12, plain modules, no frameworks beyond FastAPI.
- TS: zustand stores in `lib/store.ts`. Shared AI schemas (zod, strict structured outputs) are in `lib/plan.ts`.
- UI follows the ka-ignite.de look: black glass panels, pixel-stepped corners (`.px-corners`), Departure Mono / Tiny5, and one yellow accent (`#fff066`). Use the tokens in `app/globals.css`.

<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->
