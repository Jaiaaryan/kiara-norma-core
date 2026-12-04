"""Find coloured objects (e.g. the green cap) in a camera frame by HSV thresholding."""

from __future__ import annotations

import cv2
import numpy as np

from kiara.detection.dark_objects import Blob, table_mask

# OpenCV HSV: H 0-179, S 0-255, V 0-255
COLORS = {
    "green": ((40, 45, 30), (95, 255, 230)),  # cap S 45-130, table S < 35, box label H 98+
}


def find_color_blobs(img: np.ndarray, color: str = "green", min_area_frac: float = 5e-5,
                     max_area_frac: float = 0.3, table_only: bool = False) -> list[Blob]:
    """Compact blobs of `color`, largest first. table_only keeps blobs whose centre is on the table top
    (use it for the world camera; the wrist camera often sees no table edge)."""
    h, w = img.shape[:2]
    lo, hi = COLORS[color]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array(lo), np.array(hi))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    table = table_mask(img) if table_only else None
    blobs = []
    for c in contours:
        area = cv2.contourArea(c)
        if not (min_area_frac * w * h <= area <= max_area_frac * w * h):
            continue
        m = cv2.moments(c)
        u, v = m["m10"] / m["m00"], m["m01"] / m["m00"]
        if table is not None and not table[min(int(v), h - 1), min(int(u), w - 1)]:
            continue
        hull = cv2.contourArea(cv2.convexHull(c)) or 1.0
        blobs.append(Blob(u, v, area, cv2.boundingRect(c), area / hull))
    return sorted(blobs, key=lambda b: -b.area)
