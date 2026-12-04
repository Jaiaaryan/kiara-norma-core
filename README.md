# ElRobot (kiara-norma-core)

Rules for agents and people: [AGENTS.md](AGENTS.md). Plan: [docs/PLAN.md](docs/PLAN.md). Progress: [docs/progress-log.md](docs/progress-log.md).

Workspace for a [Norma-Core ElRobot](https://github.com/norma-core/norma-core/tree/main/hardware/elrobot) (7+1 DoF, Feetech ST3215 servos).

## Run Station

```bash
bash scripts/run-station.sh
```

Downloads NormaCore Station (pinned in the script) into `vendor/` on first run, then serves the web UI on http://localhost:8889 (bound to localhost only). Recorded data goes to `station_data/` (gitignored).

## Calibrate

In the web UI, click the arm's bus ("Calibrating Bus: <serial>"). Opening that page resets the arm's calibration.

1. Move every joint, gripper included, through its full range by hand.
2. Follower (12 V): **Auto Calibrate** drives each joint to its mechanical stop. Clear the workspace and keep a hand on the power. Leader (5 V): skip this; Station disables it below 7 V.
3. **Save**: the 3D view should follow the arm and each motor should read 0–100%. Then **Done**.

## Hardware notes

- Servo bus adapter: WCH CH343, shows up as `/dev/cu.usbmodem…`. Use a USB data cable.
