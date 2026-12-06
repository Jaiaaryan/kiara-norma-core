# PCB Bench Twin

**HardCoders' Physical AI demo.** Two NormaCore ElRobot arms hold multimeter probes the way a person does (red on the signal, black on GND) and test a Raspberry Pi Zero W program running on a Pimoroni Automation HAT. The bench measures Relay 1, finds a timing bug, repairs the program and measures again.

One website holds the presentation, two digital twins (Karlsruhe lab and hackathon rig) and the controls for the real arms.

▶ **[Watch the demo video](https://youtu.be/-mEGBeWK1Sc)**

## What the demo shows

The first program sleeps 2 s after each relay toggle instead of 1 s. The contract in [automation_hat.json](sim/boards/automation_hat.json):

| Relay 1 | Accepted |
| --- | --- |
| Time between level changes | 0.85–1.15 s |
| High level | 4.5–5.5 V |
| Low level | −0.3–0.3 V |
| Duty cycle | 40–60 % |

The arms probe Relay 1 COM against GND for 8 s. The timing fails while the levels pass, so the agent changes the one sleep call, redeploys, checks contact and measures again with the same criteria. Each revision keeps its own trace and verdict.

## Quick start

```bash
npm install
(cd sim && uv sync)
npm run dev            # web :3000 + sim :8765
```

Open [localhost:3000](http://localhost:3000) in a desktop browser, or run everything in Docker with `./bench.sh start` (`rebuild`, `logs`, `stop`).

The twin runs end-to-end without any keys. To enable the coding model, AI test plans and meter reading, copy `.env.example` to `.env` and set `OPENAI_API_KEY`. The real-arm pin finder uses the logged-in Claude Code CLI (`claude auth login`).

## Using the app

- **Vibe**: describe a Relay 1 cadence, generate the Python program, review it, then **Run & test in twin**. In real mode the program is deployed to the Pi. Results show the relay trace and a verdict per check.
- **Relay repair demo** (in Vibe): **Run relay verification** measures the fault, repairs it and captures a second trace. Both appear under **Verification results**.
- **Quick Test**: pick a terminal, a measurement and limits, or **Generate from board spec**.
- **Manual**: jog the arms, probe directly, switch torque on and off.
- **Present**: a guided walkthrough (arrow keys, **Esc** to leave). The last slide hands over to the hackathon rig, where **Real robot** connects the physical arms.
- **Settings** and the **Wiki** (with a short clip of every arm skill) are in the sidebar.

## How it works

- **Twin** ([sim/benchsim](sim/benchsim)): MuJoCo physics, IK, RRT-Connect planning and atomic skills (`probe`, `retract`, `home`, `reseat`, `check_pair`), streamed over WebSocket to a three.js scene ([components/scene](components/scene)).
- **Executor** ([lib/executor.ts](lib/executor.ts)): the AI decides *what* to measure; the executor runs a fixed procedure: set up the meter → black on GND → red on signal → verify contact → read → lift. The [agent loop](lib/loop.ts) handles deploy, evidence and repair.
- **Top camera**: a phone running IP Webcam, 595 mm above the desk, is the only camera. It locates the board through ArUco markers and reads the Extech EX330's display.
- **Real arms** ([sim/pinpipe](sim/pinpipe)): Claude finds the described pin on the top-camera photo, the ArUco markers turn the pixel into table millimetres, a per-arm fit maps that into arm coordinates, and the joint angles are solved from the ElRobot URDF and sent straight to the Feetech servos. The twin mirrors the measured joints. Reaching the planned height counts as contact; the meter reading confirms it.

## Hackathon rig

| Arm | Bus serial | Probe |
| --- | --- | --- |
| `rechts` (leader) | 5B3D049434 | red |
| `links` (follower) | 5B3E090139 | black |

1. **Layout**: set up the desk as in [hackathon.yaml](sim/config/hackathon.yaml). Print the [80 mm ArUco sheets](public/venue/fixture-markers-80mm.pdf) at actual size and check the scale bar.
2. **Calibrate** (in `sim/pinpipe`, on the machine the arms are plugged into): `python calibrate_table.py` once per sheet layout, `python robot_control.py --robot NAME calibrate` for the servo stops, then `python calibrate_robot.py --robot NAME` (hold the needle vertical twice, then touch the numbered checkerboard corners). The calibration stays valid as long as arms, sheets and phone stay in place.
3. **Try one arm** without the twin: `python goto_pin.py "Relay 1 COM" --zoom --robot rechts --dry-run`, then without `--dry-run`.
4. **Board**: the HAT sits on the Pi Zero W in its printed holder. With the Pi off, jumper **5 V → Relay 1 NO** and **GND → Relay 1 NC**. Red probe on Relay 1 COM, black on a separate GND screw ([Pimoroni guide](https://learn.pimoroni.com/article/getting-started-with-automation-hat-and-phat#relays)).
5. **Meter**: EX330 on DC V, fixed 40 V range, display face-up in the camera's view without glare. Set the camera address in **Settings → Top camera** and calibrate it.
6. **Go**: switch to **Real robot**, start slow, and keep the power cutoff and the app's E-stop within reach. Only one program may drive the servo buses at a time.

On another PC: `npm ci`, `cd sim && uv sync`, then `BENCH=hackathon npm run dev` (PowerShell: `$env:BENCH = "hackathon"; npm run dev`).

The relay blink service on the Pi is switched over SSH with [relay-pi.sh](relay-pi.sh): `./relay-pi.sh on | off | status`.

## Project map

| Path | What |
| --- | --- |
| [app](app), [components](components), [lib](lib) | Next.js app: UI, 3D scene, executor, AI routes |
| [sim/benchsim](sim/benchsim) | Twin server: physics, planning, skills, vision, electrical model |
| [sim/pinpipe](sim/pinpipe) | Real-arm pin pipeline and calibration files |
| [sim/config](sim/config) | Bench profiles (`bench.yaml` = lab, `hackathon.yaml` = rig) |
| [robot](robot) | The team's arm workspace (git subtree of kiara-norma-core `main`) |
| [public/venue](public/venue) | Venue photos and textures for the lab twin |

[AGENTS.md](AGENTS.md) has the architecture, coordinate frames and all commands. Credits: [3D models](public/models/CREDITS.md), [pin pipeline](sim/pinpipe/NOTICE.md).

Built at the hackathon by the HardCoders. Thanks to NormaCore for the ElRobot arms.
