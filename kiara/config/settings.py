"""One place for ids, URLs, poses and motion limits. Override with environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
CALIB_DIR = REPO_ROOT / "calibration"

IK_URL = os.environ.get("KIARA_IK_URL", "http://127.0.0.1:8020/api/v1")
ARM_ID = os.environ.get("KIARA_ARM_ID", "5B3E090139")

# Station camera ids (see docs/calibration.md).
CAMERAS = {
    "world": os.environ.get("KIARA_WORLD_CAM", "9ea4cacd5be94751e1eea7be90bcf628"),
    "wrist": os.environ.get("KIARA_WRIST_CAM", "aa4c8ea9314dc0a37e71742fe7c3d646"),
}

# World camera from a network stream instead of Station: a JPEG snapshot URL, e.g. the phone running "IP Webcam"
# straight above the table in Bernd's rig, http://192.168.1.192:8080/shot.jpg. Empty = Station's world camera.
# For an IP Webcam snapshot URL the MJPEG stream next to it (/video) is read; KIARA_WORLD_VIDEO_URL overrides that.
# Calibration belongs to one camera: after switching, run `teach camera` and `teach fit` again.
WORLD_URL = os.environ.get("KIARA_WORLD_URL", "")
WORLD_VIDEO_URL = os.environ.get("KIARA_WORLD_VIDEO_URL", WORLD_URL.replace("/shot.jpg", "/video")
                                 if WORLD_URL.endswith("/shot.jpg") else "")

# Slow, safe motion near the table. Never exceed MAX_* from our code.
SPEED, ACCEL = 200, 10
MAX_SPEED, MAX_ACCEL = 1200, 60
# Speed for legs well above the table (pick_place: at or above SLOW_Z): any value from SPEED to MAX_SPEED, set in the
# console. The acceleration follows it at ACCEL_PER_SPEED (200 -> 10, 400 -> 20, 1200 -> 60).
TRAVEL_SPEED = 400
ACCEL_PER_SPEED = 0.05

VERTICAL_ROLL = -1.5708  # rpy roll that points the gripper straight down


@dataclass(frozen=True)
class Pose:
    x: float
    y: float
    z: float
    yaw: float = 0.0


READY = Pose(0.16, 0.0, 0.10)  # above the table, in front of the base
PARK = Pose(0.02, 0.17, 0.08)  # swung to the arm's left, out of the world camera's table view

# Box every commanded tool point must stay inside (metres, arm frame). READY and PARK are inside it.
MOTION_BOX_X = (0.0, 0.25)
MOTION_BOX_Y = (-0.18, 0.18)
MOTION_BOX_Z = (0.0, 0.15)

# Where a vertical gripper reliably reaches the table (solve-only reach map, docs/progress-log.md).
TABLE_X = (0.11, 0.24)
TABLE_Y = (-0.12, 0.12)
