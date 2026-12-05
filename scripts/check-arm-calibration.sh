#!/usr/bin/env bash
# Compare each servo's calibrated arc (frozen in Station) with the joint range in the arm's URDF model.
# The IK service maps one onto the other linearly, so an arc that is short (the joint was not swept to both
# stops during Auto Calibrate) makes that joint's angle read too large by the percentage shown.
# Read-only. Needs Station running. Usage: bash scripts/check-arm-calibration.sh [bus serial]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/vendor/norma-core/software/station/examples/elrobot-ik-api"
SERIAL="${1:-5B3E090139}" STATION_URL="${STATION_URL:-ws://localhost:8889/api}" uv run python - <<'PY' 2>/dev/null | grep -E "^(motor|no arm)"
import asyncio, math, os
from elrobot_ik.calibration.mapper import arc_length
from elrobot_ik.kinematics.model import ElrobotModel
from elrobot_ik.station.arms import ELROBOT_MOTOR_IDS
from elrobot_ik.station.client import StationClient


async def main():
    c = StationClient(os.environ["STATION_URL"])
    await c.start()
    await c.wait_frame(5)
    limits = ElrobotModel().joint_limits
    bus = next((b for b in c.buses() if b.serial == os.environ["SERIAL"]), None)
    if bus is None:
        print("no arm", os.environ["SERIAL"], "on the station")
    else:
        for i, mid in enumerate(ELROBOT_MOTOR_IDS):
            m = bus.motor(mid)
            arc = arc_length(m.range_min, m.range_max) * 360 / 4096
            urdf = math.degrees(limits[i].span)
            flag = "  <-- redo" if abs(arc - urdf) > 5 else ""
            print(f"motor {mid}: arc {arc:6.1f} deg, model {urdf:6.1f} deg, diff {arc - urdf:+6.1f} deg, "
                  f"angle reads {(urdf / arc - 1) * 100:+5.1f}%, frozen {m.range_frozen}{flag}")
    await c.stop()

asyncio.run(main())
PY
