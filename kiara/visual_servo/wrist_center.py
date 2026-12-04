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
REF_PX = (152.0, 165.0)
PROBE_M = 0.015
GAIN = 0.7
MAX_STEP_M = 0.03
TOL_PX = 5.0
SETTLE_S = 0.8

Detector = Callable[[np.ndarray], list[Blob]]


@dataclass
class ServoLog:
    rows: list[dict] = field(default_factory=list)


def _see(cam: CameraClient, detect: Detector, ref_scale: float) -> np.ndarray:
    img = cam.grab("wrist", settle_s=SETTLE_S)
    blobs = detect(img)
    if not blobs:
        raise ArmError("object_lost", "the object is not visible in the wrist camera")
    return np.array([blobs[0].u, blobs[0].v]) / ref_scale


def _go(arm: ArmClient, x: float, y: float, z: float, yaw: float) -> None:
    r = arm.move_to(Pose(x, y, z, yaw), execute=True)
    if r["motion"]["status"] in ("timeout", "unknown"):
        raise ArmError("motion_" + r["motion"]["status"], "servo move did not finish", r)


def center_over(arm: ArmClient, cam: CameraClient, detect: Detector, x: float, y: float,
                heights: tuple[float, ...] = (0.08, 0.05), yaw: float = 0.0,
                log: ServoLog | None = None) -> tuple[float, float]:
    """Return the table point (x, y) under which the object sits, starting the search at (x, y)."""
    log = log or ServoLog()
    w = cam.grab("wrist").shape[1]
    ref_scale = w / 298.0  # REF_PX was measured on a 298-px-wide frame
    ref = np.array(REF_PX)
    for z in heights:
        _go(arm, x, y, z, yaw)
        p0 = _see(cam, detect, ref_scale)
        _go(arm, x + PROBE_M, y, z, yaw)
        px = _see(cam, detect, ref_scale)
        _go(arm, x, y + PROBE_M, z, yaw)
        py = _see(cam, detect, ref_scale)
        J = np.column_stack([(px - p0) / PROBE_M, (py - p0) / PROBE_M])  # pixels per metre
        if abs(np.linalg.det(J)) < 1e3:
            raise ArmError("servo_degenerate", f"probe moves barely moved the image (J={J.tolist()})")
        _go(arm, x, y, z, yaw)
        p = p0
        for it in range(6):
            err = ref - p
            log.rows.append({"z": z, "iter": it, "x": x, "y": y, "px": p.tolist(), "err_px": float(np.linalg.norm(err)),
                             "J": J.tolist()})
            if np.linalg.norm(err) < TOL_PX:
                break
            step = GAIN * np.linalg.solve(J, err)
            n = np.linalg.norm(step)
            if n > MAX_STEP_M:
                step *= MAX_STEP_M / n
            x, y = x + float(step[0]), y + float(step[1])
            _go(arm, x, y, z, yaw)
            p = _see(cam, detect, ref_scale)
    return x, y
