"""Find coloured objects (e.g. the green cap) in a camera frame by HSV thresholding."""

from __future__ import annotations

import cv2
import numpy as np

from kiara.detection.dark_objects import Blob

# OpenCV HSV: H 0-179, S 0-255, V 0-255
COLORS = {
    "green": ((40, 70, 40), (90, 255, 255)),
}


def find_color_blobs(img: np.ndarray, color: str = "green", min_area_frac: float = 5e-5,
                     max_area_frac: float = 0.3) -> list[Blob]:
    """Compact blobs of `color`, largest first."""
    h, w = img.shape[:2]
    lo, hi = COLORS[color]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array(lo), np.array(hi))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    blobs = []
    for c in contours:
        area = cv2.contourArea(c)
        if not (min_area_frac * w * h <= area <= max_area_frac * w * h):
            continue
        m = cv2.moments(c)
        hull = cv2.contourArea(cv2.convexHull(c)) or 1.0
        blobs.append(Blob(m["m10"] / m["m00"], m["m01"] / m["m00"], area, cv2.boundingRect(c), area / hull))
    return sorted(blobs, key=lambda b: -b.area)
