# PCB Bench Twin

HardCoders’ Physical AI demo follows a Raspberry Pi Zero W program from deployment to verification on a Pimoroni Automation HAT. Two NormaCore ElRobots place multimeter probes, and the bench measures Relay 1, repairs a timing bug and measures again. The same website hosts the presentation, two digital twins and controls for the physical rig.

## Start the demo

```bash
npm install
(cd sim && uv sync)
npm run dev
```

Open [the desktop app](http://localhost:3000). In **Vibe**, request a Relay 1 cadence, generate the Python program and review it before deployment. **Run & test in twin** loads the program and runs the bench verification. In Real robot mode the app uses the configured Pi deployment, or prompts the operator to start the program. Results include the relay trace and a verdict for each check.

Use **Quick Test** to select a terminal, measurement and acceptance limits for the running program. Use **Manual** to jog and probe directly. [Settings](http://localhost:3000/settings) and the [Wiki](http://localhost:3000/wiki) are available from the sidebar.

To try the timing repair, open **Relay repair demo** in Vibe and select **Run relay verification**. A measured timing fault triggers a repair and a second capture. Both readings appear under **Verification results**.

Click **Present** for a guided walkthrough. Use **Back** and **Next** or the arrow keys to advance, and **Esc** to exit. The last slide starts with the original timing bug in the lab twin. After the measured result appears, **Next** opens the hackathon rig controls. Choose **Real robot** and confirm to connect the physical arms.

With Docker, run `./bench.sh start`. Use `./bench.sh rebuild` after code changes. The twin works without an OpenAI key. To use the coding model or physical cameras, create `.env` from `.env.example` and set `OPENAI_API_KEY`.

## What the test proves

The initial program waits 2 seconds after every toggle instead of 1 second. One complete on/off cycle should take 2 seconds. In **Quick Test → Plan from a prompt or board specification**, **Generate from board spec** compiles the acceptance criteria in [automation_hat.json](sim/boards/automation_hat.json) into a repeatable procedure independent of the program revision.

| Relay 1 contract | Acceptable range |
| --- | --- |
| Time between level changes | 0.85–1.15 s |
| High level | 4.5–5.5 V |
| Low level | −0.3–0.3 V |
| Duty cycle | 40–60% |

The bench probes Relay 1 COM against GND and captures 8 seconds of voltage. When timing fails but the voltage levels are valid, the loop can change the argument of the one sleep call between toggles. It deploys the new revision, verifies contact and captures another trace with the same criteria. Each revision retains its own measured evidence. Demo mode uses the simulated meter and a built-in timing repair. With demo mode off, the coding model proposes the delay from the observed failure.

## Connect the hackathon rig

1. Select the **Hackathon** profile in Simulation. Match the physical setup to [hackathon.yaml](sim/config/hackathon.yaml). Measure the arm bases, probe height, marker centers and camera locations. Print the [80 mm ArUco sheets reused from NormaCore](public/venue/fixture-markers-80mm.pdf) at actual size and check the scale bar.
2. Connect the two servo buses and calibrate the joint zeros and directions in [calibration.yaml](sim/config/calibration.yaml). For a local server, run `cd sim && uv sync --extra hardware`. With Docker, map the USB devices in [docker-compose.yml](docker-compose.yml). Do not have the bench server and Station drive the same buses simultaneously. Enter Real mode with both buses connected. The server reads all 14 joint positions and uses those measured positions for the initial hold. MuJoCo mirrors the calibrated motion using the probe holders mounted on the motor-7 horns. The physical verdict comes from the meter LCD or SCPI. Dry-run above the fixture before probing.
3. The HAT sits on a Raspberry Pi Zero W v1.1 in the small printed holder, which supports the overhanging side of the HAT so the stack lies level on the desk. With the Pi powered off, jumper its HAT’s labeled **5 V → Relay 1 NO** and **GND → Relay 1 NC**. The meter red lead goes to V and its probe touches Relay 1 COM. Black goes to meter COM and its probe touches a separate HAT GND screw. Use the low-voltage 5 V fixture. See the [Pimoroni wiring and library guide](https://learn.pimoroni.com/article/getting-started-with-automation-hat-and-phat#relays).
4. Set the Extech EX330 to DC V on the fixed 40 V range. In **Settings → Cameras**, assign the overview and DMM USB feeds. Frame the LCD so the digits and decimal point fill the meter feed without glare. Use the 1920 × 1080 overview feed when available, with the FOV measured for that mode. Assign the wrist camera or disable its refinement. The EX330 updates the display about twice per second. The camera capture timestamps frames before transcription. See the [EX330 manual](https://www.manualslib.com/manual/577521/Extech-Instruments-Ex330.html?page=19).
5. Install Pimoroni’s `automationhat` Python library on the Pi. Leave `dut.ssh` unset for an operator deployment prompt, or set `host`, `user`, `path` and `restart` in the active profile. Use key-based SSH and a restart command that verifies the relay program is running. For example, use an existing Pi systemd service configured with the Python environment that contains `automationhat` and run `systemctl --user restart relay-demo && systemctl --user is-active relay-demo` after the upload.
6. In the app, switch to **Real robot**, start with a low speed override, and keep physical power cutoff and the app E-stop accessible. Vibe checks both buses, the camera assignments and AI availability before the run starts.

### Control the relay blink service

The [relay helper](relay-pi.sh) connects over SSH to `relayadmin@192.168.1.41` (`relay-pi`) and controls the Pi’s `relay-cycle.service`. Run it from the repository root.

```bash
./relay-pi.sh on       # Start blinking Relay 1
./relay-pi.sh off      # Stop blinking and turn Relay 1 off
./relay-pi.sh status   # Check whether the service is active or inactive
```

The Pi’s SSH host key must already be in your known hosts. The helper uses normal SSH authentication or, if a saved password is present, reads it with `sshpass` from `${XDG_CONFIG_HOME:-$HOME/.config}/relay-pi/ssh-password`. Keep that file private with permissions `0600`. Stopping the service leaves it enabled at boot.

## Project map

- The **Lab** camera preset looks down the maker-space aisle. The [presentation](lib/presentation.ts) follows the route from the event room through the glass vestibule to the electronics benches. The venue geometry uses estimated dimensions from the Karlsruhe walkthrough (`IMG_8624.MOV`) and the [reference photos](public/venue). The two `ka-street-*.webp` textures are rectified façade crops from that walkthrough.
- [Bench executor](lib/executor.ts) compiles and runs the fixed probe procedure. [Agent loop](lib/loop.ts) handles deployment, evidence and repair.
- Both twins use the black ElRobot pair, horn-mounted probe holders, fixture and motion settings in [hackathon.yaml](sim/config/hackathon.yaml). The [lab bench](sim/config/bench.yaml) has a scope and bench DMM. The first-floor rig has an Extech EX330 read by the top camera.
- [AGENTS.md](AGENTS.md) has the architecture, branch rules and development commands. See [model credits](public/models/CREDITS.md) for downloaded assets.
