<img src="assets/icon.svg" width="64" height="64" alt="">

# PCB Bench Twin

Digital twin of a robotic PCB test bench. Two ElRobot 7-DOF arms with 3D-printed probe grippers measure the way a person does: one arm puts the red probe on the signal, the other puts the black probe on GND, and the multimeter and oscilloscope both see the voltage between them. Cameras and AI vision find the pins and read the instruments, the instruments set themselves up for each measurement, and the app writes a plain-language report. Everything runs in a MuJoCo simulation first; the same UI drives the real arms over USB.

Hackathon build: see [AGENTS.md](AGENTS.md) for the architecture and the working rules.

## Run (Docker)

```bash
./bench.sh start      # build + start web (:3000) and sim server (:8765); creates .env from .env.example
./bench.sh restart    # restart both containers
./bench.sh stop       # stop and remove them
./bench.sh rebuild    # rebuild images after code changes
./bench.sh logs       # follow the logs
./bench.sh status
```

Open http://localhost:3000 (desktop browser). Put your `OPENAI_API_KEY` in `.env`, then `./bench.sh restart`.
`sim/config` and `sim/boards` are mounted into the sim container, so bench.yaml edits only need a restart. For the real arms, uncomment the `devices:` block in `docker-compose.yml`.

## Run (local dev)

```bash
npm install
(cd sim && uv sync)          # Python 3.12 sim/robot server (MuJoCo, ruckig, OpenCV)
cp .env.example .env         # add OPENAI_API_KEY
npm run dev                  # web on :3000 + sim server on :8765
```

Without `OPENAI_API_KEY` the sim still runs end to end: the planner falls back to a demo plan from the simulated board's netlist, and readings come from the simulated instruments.

## How a measurement works

1. The AI picks the probe points (signals and 2-4 ground points) and what to expect (DC level, or a waveform with frequency/duty).
2. The instruments are set up for it automatically: DMM function, scope V/div, time/div and trigger level. With no SCPI connection on the real bench (or with Settings → Instruments → Ask operator), a dialog tells the operator what to set.
3. The black probe goes onto a GND point from which the red probe can still reach the signal. Both arms are planned together, and the probes lean away from each other. The black probe stays put between measurements if it can.
4. The red probe goes onto the signal. Each probe sits in a sprung collet with a hall switch, which gives about 0.6 N contact force and a contact signal.
5. Contact is verified like on a real bench: both switches must be closed, the DMM must not wander and the scope must not show 50 Hz hum. Otherwise the probe reseats (up to 3 times).
6. The DMM and scope are read by camera + AI, with the instrument API as a cross-check. If the trace is clipped or not triggered, Autoset is pressed first. Then the red probe lifts.

## Probe gripper

`sim/tools/make_probe_gripper.py` generates the printable parts in `public/models/elrobot/`:

| Part | What it does |
|---|---|
| `Probe_Jaw_01/02.stl` | Stock ElRobot jaw carriage plus a stiff finger with a 90° V-groove. The gripper servo clamps the Ø16 carrier, and it centres itself. |
| `Probe_Carrier.stl` / `Probe_Carrier_Cam.stl` | Sleeve with a collar (axial stop on the finger tips) and a key rib (anti-rotation). The `_Cam` version has the 1/4" wrist-camera bracket. |
| `Probe_Slider.stl` | Split collet for a Ø10 mm needle probe: 4 mm travel, 0.4 N preload, 0.2 N/mm spring, magnet + hall switch at 0.6 mm. |

Per arm you also need a needle test probe (Ø10 mm handle), a Ø8×20 mm spring (~0.2 N/mm), a 3×2 mm magnet, a hall switch (A3144 / DRV5032) and an M3 screw. Print in PETG, 0.2 mm layers, 4 walls.

Wiring: red and black probe leads go to a BNC-to-dual-banana adapter on scope CH1, and stackable banana patch leads run from the adapter to DMM V/COM. The scope ground is earth, so the black probe must always be on GND.

## Using it

- **Home**: optionally drop a PCB photo, type what to check (e.g. "check vcc voltage, and pwm signal on pin 7"), then **Generate plan** → **Run**. The report opens when the run finishes.
- **Manual**: jog either arm (cartesian or joints), click a point on the board to probe it, reseat, watch probe force and contact switch, set up the instruments or press Autoset, take camera snapshots.
- **Settings**: cameras (sim or USB device, resolution, FOV), board placement, instrument API, AI, render quality, hardware.
- **Wiki**: how the pipeline works, the skill list, and the checklist for going real.
- **Bottom bar**: Simulation / Real, the global speed override, and the E-stop (also `Esc`).

## Cameras

| Role | Sim | Real |
|---|---|---|
| Overview 45° | front tripod, sees the ArUco fixture | USB webcam |
| Gripper | on the black probe's carrier (follower) | USB webcam |
| Scope | hanging from the shelf | USB webcam |
| DMM | hanging from the shelf | USB webcam |

Poses and FOVs live in `sim/config/bench.yaml`. USB devices are picked in Settings → Cameras.

## Going real

1. Print the fixture markers from `http://localhost:8765/api/aruco/0.png` … `3.png`. The black square must measure exactly 28 mm.
2. Measure the arm bases, the instruments and the camera poses into `sim/config/bench.yaml`.
3. Print and fit the probe grippers, and wire the adapter and patch leads.
4. Set the serial ports and calibrate the zero ticks in `sim/config/calibration.yaml` (local: `cd sim && uv sync --extra hardware`; Docker: uncomment `devices:`).
5. Assign the USB webcams in Settings → Cameras.
6. Optional: SCPI addresses for the scope and DMM in bench.yaml (otherwise the operator gets setup dialogs).
7. Switch to **Real**, set the override to 10–20 %, and keep a hand on the E-stop.

## Assets

- ElRobot meshes and kinematics: [norma-core/hardware/elrobot](https://github.com/norma-core/norma-core/tree/main/hardware/elrobot).
- HDRI and textures: Poly Haven (CC0).
- The bench, instruments and PCBs in the scene are procedural, modelled from the bench photos. The downloaded GLB alternatives in `public/models/` are credited in [public/models/CREDITS.md](public/models/CREDITS.md).
