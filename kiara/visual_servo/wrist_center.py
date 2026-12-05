"""Centre the gripper over an object using only the wrist camera (no prior camera calibration).

At each hover height the arm makes two small probe moves (+x, +y) to measure how the object's pixel
moves per metre (the image Jacobian), then steps until the object sits at the reference pixel (where an
object between the jaws appears). Lower heights refine the result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from kiara.arm.client import ArmClient, ArmError
from kiara.camera.client import CameraClient
from kiara.config.settings import Pose
from kiara.detection.dark_objects import Blob

# Pixel (298x224 frame) where an object held between the jaws appears: the jaw gap centre.
REF_PX = (152.0, 165.0)  # jaw gap, measured on the 298x224 (4:3) frame


def to_ref_frame(u: float, v: float, w: int, h: int) -> np.ndarray:
    """Map a pixel of a w x h wrist frame into the 298x224 frame REF_PX was measured in. Wider (16:9) modes of
    this camera show the same 4:3 picture plus extra columns on both sides, at the same scale."""
    scale = h / 224.0
    return np.array([(u - (w - h * 4 / 3) / 2) / scale, v / scale])
PROBE_M = 0.015
GAIN = 0.7
MAX_STEP_M = 0.03
TOL_PX = 5.0
SETTLE_S = 0.8

Detector = Callable[[np.ndarray], list[Blob]]


@dataclass
class ServoLog:
    rows: list[dict] = field(default_factory=list)


def _see(cam: CameraClient, detect: Detector, size: tuple[int, int]) -> np.ndarray:
    img = cam.grab("wrist", settle_s=SETTLE_S)
    blobs = detect(img)
    if not blobs:
        raise ArmError("object_lost", "the object is not visible in the wrist camera")
    return to_ref_frame(blobs[0].u, blobs[0].v, *size)


def _go(arm: ArmClient, x: float, y: float, z: float, yaw: float) -> None:
    r = arm.move_to(Pose(x, y, z, yaw), execute=True)
    if r["motion"]["status"] in ("timeout", "unknown"):
        raise ArmError("motion_" + r["motion"]["status"], "servo move did not finish", r)


# Viewpoints (x, y, z) scanned when the object is not in view: wide, high looks across the table.
SEARCH_POINTS = [(0.16, 0.0, 0.10), (0.17, -0.08, 0.08), (0.17, 0.08, 0.08),
                 (0.20, -0.05, 0.08), (0.20, 0.05, 0.08), (0.13, -0.10, 0.08), (0.13, 0.10, 0.08)]


def search(arm: ArmClient, cam: CameraClient, detect: Detector, yaw: float = 0.0) -> tuple[float, float]:
    """Visit viewpoints until the wrist camera sees the object; return that viewpoint's (x, y)."""
    for x, y, z in SEARCH_POINTS:
        if not arm.can_reach(Pose(x, y, z, yaw)):
            continue
        _go(arm, x, y, z, yaw)
        if detect(cam.grab("wrist", settle_s=SETTLE_S)):
            return x, y
    raise ArmError("object_not_found", "the wrist camera did not see the object from any search viewpoint")


def center_over(arm: ArmClient, cam: CameraClient, detect: Detector, x: float, y: float,
                heights: tuple[float, ...] = (0.05, 0.04), yaw: float = 0.0,
                log: ServoLog | None = None) -> tuple[float, float]:
    """Return the table point (x, y) under which the object sits, starting the search at (x, y).

    Lower hover heights reach further out (x 0.23 at z 0.05, 0.24 at z 0.04), so steps toward an
    unreachable point are shortened to the reachable edge instead of failing.
    """
    log = log or ServoLog()
    frame = cam.grab("wrist")
    size = (frame.shape[1], frame.shape[0])
    ref = np.array(REF_PX)
    for z in heights:
        _go(arm, x, y, z, yaw)
        p0 = _see(cam, detect, size)
        cols = []
        for axis in (0, 1):
            for d in (PROBE_M, -PROBE_M):  # probe away from the reach limit when +d is unreachable
                q = [x, y]
                q[axis] += d
                if arm.can_reach(Pose(q[0], q[1], z, yaw)):
                    break
            else:
                raise ArmError("servo_probe_unreachable", f"cannot probe axis {axis} at ({x:.3f}, {y:.3f}, {z})")
            _go(arm, q[0], q[1], z, yaw)
            cols.append((_see(cam, detect, size) - p0) / d)
        J = np.column_stack(cols)  # pixels per metre of tool motion
        if abs(np.linalg.det(J)) < 1e3:
            raise ArmError("servo_degenerate", f"probe moves barely moved the image (J={J.tolist()})")
        _go(arm, x, y, z, yaw)
        p = p0
        for it in range(6):
            err = ref - p
            log.rows.append({"z": z, "iter": it, "x": x, "y": y, "px": p.tolist(),
                             "err_px": float(np.linalg.norm(err)), "J": J.tolist()})
            if np.linalg.norm(err) < TOL_PX:
                break
            step = GAIN * np.linalg.solve(J, err)
            n = np.linalg.norm(step)
            if n > MAX_STEP_M:
                step *= MAX_STEP_M / n
            for _ in range(4):  # shorten toward the reachable edge
                if arm.can_reach(Pose(x + float(step[0]), y + float(step[1]), z, yaw)):
                    break
                step *= 0.5
            else:
                log.rows.append({"z": z, "iter": it, "note": "at reach limit"})
                break
            last = (x, y)
            x, y = x + float(step[0]), y + float(step[1])
            _go(arm, x, y, z, yaw)
            try:
                p = _see(cam, detect, size)
            except ArmError:  # hidden behind a jaw: go back to where it was last seen and stop here
                x, y = last
                _go(arm, x, y, z, yaw)
                log.rows.append({"z": z, "iter": it, "note": "object lost after step; reverted"})
                break
    return x, y
