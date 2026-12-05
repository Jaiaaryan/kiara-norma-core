# PCB Bench Twin

HardCoders' Physical AI demo: two NormaCore ElRobot arms hold multimeter probes the way a person would (red on the signal, black on GND) and test a Raspberry Pi Zero W program running on a Pimoroni Automation HAT. The bench measures Relay 1, finds a timing bug, repairs it and measures again. One website holds the presentation, two digital twins (lab and hackathon rig) and the controls for the real arms.

## Quick start

```bash
npm install
(cd sim && uv sync)
npm run dev            # web :3000 + sim :8765
```

Open [localhost:3000](http://localhost:3000) on a desktop browser. Or run everything in Docker with `./bench.sh start` (`rebuild` after code changes, `logs`, `stop`).

The twin runs end-to-end without any keys. Create `.env` from `.env.example` and set `OPENAI_API_KEY` to enable the coding model, AI test plans and meter reading. The real-arm pin finder uses the logged-in Claude Code CLI (`claude auth login`).

## Using the app

- **Vibe**: describe a Relay 1 cadence, generate the Python program, review it, then **Run & test in twin**. In real mode the program is deployed to the Pi (or the operator is asked to start it). Results show the relay trace and a verdict per check.
- **Relay repair demo** (in Vibe): **Run relay verification** measures the timing fault, repairs it and captures a second trace. Both appear under **Verification results**.
- **Quick Test**: pick a terminal, a measurement and limits, or **Generate from board spec**.
- **Manual**: jog the arms and probe directly, torque on/off.
- **Present**: a guided walkthrough (arrow keys, **Esc** to leave). The last slide hands over to the hackathon rig, where **Real robot** connects the physical arms.
- [Settings](http://localhost:3000/settings) and the [Wiki](http://localhost:3000/wiki) (with short clips of every arm skill) are in the sidebar.

## What the test proves

The first program sleeps 2 s after each toggle instead of 1 s. The contract in [automation_hat.json](sim/boards/automation_hat.json):

| Relay 1 | Accepted |
| --- | --- |
| Time between level changes | 0.85–1.15 s |
| High level | 4.5–5.5 V |
| Low level | −0.3–0.3 V |
| Duty cycle | 40–60% |

The bench probes Relay 1 COM against GND for 8 s. If timing fails but the levels are fine, the loop changes the one sleep call, redeploys, checks contact and measures again with the same criteria. Every revision keeps its own evidence. Demo mode uses the simulated meter and a built-in fix; otherwise the coding model proposes the delay from the measured failure.

## How it works

- **Twin** ([sim/benchsim](sim/benchsim)): MuJoCo physics, IK, RRT-Connect planning and atomic skills (`probe`, `retract`, `home`, `reseat`, `check_pair`, …), streamed over WebSocket to a three.js scene ([components/scene](components/scene)).
- **Executor** ([lib/executor.ts](lib/executor.ts)): the AI decides *what* to measure; the executor runs a fixed procedure: set up the meter → black on GND → red on signal → verify contact → read → lift. The [agent loop](lib/loop.ts) handles deploy, evidence and repair.
- **Top camera**: a phone running IP Webcam, 595 mm above the desk, is the only camera. It locates the board via ArUco markers and reads the Extech EX330's LCD.
- **Real arms** ([sim/pinpipe](sim/pinpipe), `real.driver: pinpipe`): Claude finds the described pin on the top-camera photo, ArUco markers turn the pixel into table millimetres, a per-arm fit maps that into arm coordinates, and the joints are solved from the ElRobot URDF and sent straight to the Feetech servos. The twin mirrors the measured joints. There is no contact sensor yet: reaching the planned height counts as contact and the reading confirms it.

## The hackathon rig

| Arm | Bus serial | Probe |
| --- | --- | --- |
| `rechts` (leader) | 5B3D049434 | red |
| `links` (follower) | 5B3E090139 | black |

1. **Layout**: match the desk to [hackathon.yaml](sim/config/hackathon.yaml). Print the [80 mm ArUco sheets](public/venue/fixture-markers-80mm.pdf) at actual size and check the scale bar.
2. **Calibrate** (in `sim/pinpipe`, on the machine the arms are plugged into): `python calibrate_table.py` once per sheet layout, `python robot_control.py --robot NAME calibrate` for the servo stops, then `python calibrate_robot.py --robot NAME` (hold the needle vertical twice, touch the numbered checkerboard corners). Both arms are calibrated (leave-one-out error about 8 mm left, 5 mm right); this stays valid while arms, sheets and phone stay put.
3. **Try one arm** without the twin: `python goto_pin.py "Relay 1 COM" --zoom --robot rechts --dry-run`, then without `--dry-run`.
4. **DUT**: the HAT sits on the Pi Zero W in its printed holder. With the Pi off, jumper **5 V → Relay 1 NO** and **GND → Relay 1 NC**. Red probe on Relay 1 COM, black on a separate GND screw. See the [Pimoroni guide](https://learn.pimoroni.com/article/getting-started-with-automation-hat-and-phat#relays).
5. **Meter**: EX330 on DC V, fixed 40 V range, LCD face-up in the camera's view without glare. Set the camera address in **Settings → Top camera** and calibrate it.
6. **Go**: switch to **Real robot**, start slow, and keep the power cutoff and the app's E-stop in reach. Only one program may drive the servo buses at a time (not Station, not the kiara console).

Another PC: `npm ci`, `cd sim && uv sync`, then `BENCH=hackathon npm run dev` (PowerShell: `$env:BENCH = "hackathon"; npm run dev`).

### Relay blink service

[relay-pi.sh](relay-pi.sh) controls `relay-cycle.service` on the Pi (`relayadmin@192.168.1.41`) over SSH:

```bash
./relay-pi.sh on | off | status
```

The Pi's host key must be in your known hosts. A saved password can live in `${XDG_CONFIG_HOME:-$HOME/.config}/relay-pi/ssh-password` (mode `0600`).

## Project map

| Path | What |
| --- | --- |
| [app](app), [components](components), [lib](lib) | Next.js app: UI, 3D scene, executor, AI routes |
| [sim/benchsim](sim/benchsim) | Twin server: physics, planning, skills, vision, electrical model |
| [sim/pinpipe](sim/pinpipe) | Real-arm pin pipeline and calibration files |
| [sim/config](sim/config) | Bench profiles (`bench.yaml` = lab, `hackathon.yaml` = rig) |
| [robot](robot) | The team's arm workspace (git subtree of kiara-norma-core `main`) |
| [public/venue](public/venue) | Venue photos and textures for the Karlsruhe lab twin |

[AGENTS.md](AGENTS.md) has the architecture, frames, branch rules and all commands. Credits: [models](public/models/CREDITS.md), [pin pipeline](sim/pinpipe/NOTICE.md).

Built at the hackathon by the HardCoders. Thanks to NormaCore for the ElRobot and to everyone who lent a probe. 🔧
