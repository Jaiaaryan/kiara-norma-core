"""Find small dark objects lying on a bright table in a camera frame.

The table is the largest bright, low-saturation region. Objects are dark blobs inside the table's
convex hull that do not touch its outline (that excludes the arm base, table edges and background).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import cv2
import numpy as np


@dataclass
class Blob:
    u: float  # centroid, pixels (x right)
    v: float  # centroid, pixels (y down)
    area: float
    bbox: tuple[int, int, int, int]  # x, y, w, h
    solidity: float

    def as_dict(self) -> dict:
        return asdict(self)


def table_mask(img: np.ndarray) -> np.ndarray:
    """Filled convex hull of the largest bright, unsaturated region (the table top)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    bright = ((hsv[:, :, 2] > 140) & (hsv[:, :, 1] < 60)).astype(np.uint8) * 255
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(bright)
    if n <= 1:
        return np.zeros(img.shape[:2], np.uint8)
    biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    pts = cv2.findNonZero((labels == biggest).astype(np.uint8))
    mask = np.zeros(img.shape[:2], np.uint8)
    cv2.fillConvexPoly(mask, cv2.convexHull(pts), 255)
    return mask


def find_dark_blobs(img: np.ndarray, min_area_frac: float = 1e-4, max_area_frac: float = 0.02,
                    min_solidity: float = 0.7) -> list[Blob]:
    """Dark, compact blobs fully inside the table area, largest first."""
    h, w = img.shape[:2]
    table = table_mask(img)
    inner = cv2.erode(table, np.ones((7, 7), np.uint8))
    gray = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    table_level = float(np.median(gray[table > 0])) if table.any() else 200.0
    dark = ((gray < table_level * 0.4) & (table > 0)).astype(np.uint8) * 255
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    blobs: list[Blob] = []
    for c in contours:
        area = cv2.contourArea(c)
        if not (min_area_frac * w * h <= area <= max_area_frac * w * h):
            continue
        # must lie inside the table, not on its outline
        if not all(inner[min(max(int(p[0][1]), 0), h - 1), min(max(int(p[0][0]), 0), w - 1)] for p in c):
            continue
        hull_area = cv2.contourArea(cv2.convexHull(c)) or 1.0
        solidity = area / hull_area
        if solidity < min_solidity:
            continue
        m = cv2.moments(c)
        blobs.append(Blob(m["m10"] / m["m00"], m["m01"] / m["m00"], area, cv2.boundingRect(c), solidity))
    return sorted(blobs, key=lambda b: -b.area)


def draw(img: np.ndarray, blobs: list[Blob]) -> np.ndarray:
    out = img.copy()
    for i, b in enumerate(blobs):
        x, y, bw, bh = b.bbox
        cv2.rectangle(out, (x, y), (x + bw, y + bh), (0, 0, 255), 1)
        cv2.drawMarker(out, (int(round(b.u)), int(round(b.v))), (0, 255, 0), cv2.MARKER_CROSS, 8, 1)
        cv2.putText(out, str(i), (x, y - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 0, 255), 1)
    return out
