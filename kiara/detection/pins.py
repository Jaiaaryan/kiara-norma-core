"""Pads, pins and holes of a board, from a top view of its surface (kiara.mapping TopView).

Ported from Bernd Klein's sim/benchsim/vision.py (branch beklein/pcb-bench-twin): crop_with_grid and
snap_to_feature. The flow is the same: a metric picture of the board top with a labelled millimetre grid is shown
to the chat model, which names the contact it wants in those coordinates; snap() then moves that coarse point onto
the nearest bright metal blob (pad, pin, screw head) or dark hole (socket).

Coordinates are arm x, y in metres; the grid on the picture is labelled in arm millimetres. The picture has arm +X
up and +Y left. Blob sizes are judged in mm^2, so the top view must be taken at the height of the board's surface.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from kiara.mapping.table_homography import TopView

AREA_MM2 = (0.15, 6.0)  # a pad, pin or hole is this large
HOLE_PENALTY_MM = 0.15  # at equal distance metal wins over a hole


def features(view: TopView) -> list[dict]:
    """Every pad-like blob in the view: {"kind": "metal" | "hole", "x", "y" (arm metres), "area_mm2"}."""
    img, ppm = view.img, view.px_per_mm
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    # bright metallic (gold / silver / tin) blobs
    metal = ((hsv[..., 2] > 150) & ((hsv[..., 1] < 90) | ((hsv[..., 0] > 12) & (hsv[..., 0] < 35)))).astype(np.uint8)
    dark = (gray < min(max(30, np.percentile(gray, 8)), np.median(gray) - 20)).astype(np.uint8)  # darker than the board
    out = []
    for kind, mask in (("metal", metal), ("hole", dark)):
        n, _, stats, cents = cv2.connectedComponentsWithStats(mask)
        for i in range(1, n):
            area = stats[i, cv2.CC_STAT_AREA] / ppm ** 2
            if AREA_MM2[0] < area < AREA_MM2[1]:
                x, y = view.to_table(cents[i][0] + 0.5, cents[i][1] + 0.5)
                out.append({"kind": kind, "x": round(x, 4), "y": round(y, 4), "area_mm2": round(float(area), 2)})
    return out


def snap(view: TopView, x: float, y: float, radius_mm: float = 2.0) -> dict:
    """Move a coarse point onto the nearest pad / pin / hole centre within radius_mm."""
    cands = []
    for f in features(view):
        d = math.hypot(f["x"] - x, f["y"] - y) * 1000
        if d <= radius_mm:
            cands.append((d + (HOLE_PENALTY_MM if f["kind"] == "hole" else 0), d, f))
    if not cands:
        return {"x": x, "y": y, "snapped": False, "reason": "no pad-like feature nearby"}
    _, d, f = min(cands, key=lambda c: c[0])
    return {"x": f["x"], "y": f["y"], "snapped": True, "kind": f["kind"], "shift_mm": round(d, 2),
            "area_mm2": f["area_mm2"]}


def _label(img, text, org, fs):
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, fs, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, fs, (255, 255, 255), 1, cv2.LINE_AA)


def draw_grid(view: TopView, out_px: int = 900, grid_mm: float = 5.0, marks: list[tuple[float, float]] | None = None) -> np.ndarray:
    """The view scaled to out_px with a millimetre grid in arm coordinates: x (mm) is labelled along the left edge
    and grows upwards, y (mm) along the top edge and grows to the left. marks: arm points drawn as magenta crosses."""
    n = view.img.shape[0]
    k = out_px / n
    out = cv2.resize(view.img, (out_px, out_px), interpolation=cv2.INTER_CUBIC)
    overlay = out.copy()
    size_mm = n / view.px_per_mm
    x1, y1 = view.x_top * 1000, view.y_left * 1000
    xs = np.arange(math.ceil((x1 - size_mm) / grid_mm) * grid_mm, x1 + 1e-6, grid_mm)
    ys = np.arange(math.ceil((y1 - size_mm) / grid_mm) * grid_mm, y1 + 1e-6, grid_mm)
    px = lambda x, y: tuple(int(round(c * k)) for c in view.to_px(x / 1000, y / 1000))  # noqa: E731
    for g in xs:
        major = abs(g / (grid_mm * 2) - round(g / (grid_mm * 2))) < 1e-6
        cv2.line(overlay, (0, px(g, 0)[1]), (out_px, px(g, 0)[1]), (0, 230, 255) if major else (0, 180, 210), 1, cv2.LINE_AA)
    for g in ys:
        major = abs(g / (grid_mm * 2) - round(g / (grid_mm * 2))) < 1e-6
        cv2.line(overlay, (px(0, g)[0], 0), (px(0, g)[0], out_px), (0, 230, 255) if major else (0, 180, 210), 1, cv2.LINE_AA)
    out = cv2.addWeighted(overlay, 0.55, out, 0.45, 0)
    fs = max(0.35, out_px / 2200)
    for g in xs:
        _label(out, f"x {g:g}", (2, px(g, 0)[1] - 3), fs)
    for g in ys:
        _label(out, f"y {g:g}", (px(0, g)[0] + 2, 14), fs)
    for mx, my in marks or []:
        cv2.drawMarker(out, tuple(int(round(c * k)) for c in view.to_px(mx, my)), (255, 0, 255), cv2.MARKER_CROSS, 24, 2)
    return out
