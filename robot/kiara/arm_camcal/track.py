"""Pick the calibration object among world-camera detections: the camera only watches, the arm says where it put it.

Once a few samples exist, a homography fitted to them predicts where the object should appear; only a blob
within GATE_PX of that prediction counts (anything else is scenery or a false detection). Before that, the
largest blob is taken.
"""

from __future__ import annotations

import cv2
import numpy as np

GATE_PX_AT_640 = 45.0  # search radius at 640 px frame width; scaled to the actual width
MIN_FOR_GATE = 4


def predict_pixel(px: list[tuple[float, float]], xy: list[tuple[float, float]],
                  x: float, y: float) -> tuple[float, float] | None:
    """Where table point (x, y) should appear, from the samples so far (None with too few)."""
    if len(px) < MIN_FOR_GATE:
        return None
    H, _ = cv2.findHomography(np.array(xy, float), np.array(px, float), 0)  # table -> pixel
    if H is None:
        return None
    u, v = cv2.perspectiveTransform(np.array([[[x, y]]], float), H)[0, 0]
    return float(u), float(v)


def select(blobs: list[dict], predicted: tuple[float, float] | None, frame_w: int) -> dict | None:
    if not blobs:
        return None
    if predicted is None:
        return max(blobs, key=lambda b: b["area"])
    gate = GATE_PX_AT_640 * frame_w / 640
    near = [b for b in blobs if np.hypot(b["u"] - predicted[0], b["v"] - predicted[1]) < gate]
    return min(near, key=lambda b: np.hypot(b["u"] - predicted[0], b["v"] - predicted[1])) if near else None
