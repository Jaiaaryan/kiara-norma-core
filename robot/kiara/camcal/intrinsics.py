"""Camera intrinsics from views of the printed chessboard (9x6 inner corners, 25 mm squares).

Views are collected one at a time from the live camera (capture), stored under data/calib/<role>/ (corner pixels in
views.json, the frames as JPEGs), and turned into calibration/<role>_cam.yaml by calibrate(): camera matrix K,
distortion coefficients, RMS reprojection error. The web UI drives these functions; from a shell:

    uv run python -m kiara.camcal.intrinsics world            # calibrate from the stored views
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np
import yaml

from kiara.config.settings import CALIB_DIR, DATA_DIR

PATTERN = (9, 6)  # inner corners (columns, rows)
SQUARE_M = 0.025
MIN_VIEWS = 10
MIN_SHIFT_FRAC = 0.04  # a new view must differ from every stored one by this fraction of the image width
COVER_CELLS = (6, 4)  # coverage = share of these image cells that hold at least one corner
QUICK_WIDTH = 640


def _dir(role: str) -> Path:
    return DATA_DIR / "calib" / role


def _load(role: str) -> dict:
    f = _dir(role) / "views.json"
    return json.loads(f.read_text()) if f.exists() else {"image_size": None, "views": []}


def quick_corners(img: np.ndarray) -> np.ndarray | None:
    """Fast, coarse chessboard check on a small copy (for the live preview). Corners in full-frame pixels."""
    s = QUICK_WIDTH / img.shape[1]
    small = cv2.cvtColor(cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    ok, c = cv2.findChessboardCorners(small, PATTERN, flags=cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_FAST_CHECK)
    return c.reshape(-1, 2) / s if ok else None


def find_corners(img: np.ndarray) -> np.ndarray | None:
    """Accurate sub-pixel corners (Nx2), or None when the whole board is not in view."""
    if quick_corners(img) is None:
        return None
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    ok, c = cv2.findChessboardCornersSB(gray, PATTERN, flags=cv2.CALIB_CB_NORMALIZE_IMAGE | cv2.CALIB_CB_ACCURACY)
    return c.reshape(-1, 2).astype(float) if ok else None


def coverage(views: list[dict], size: tuple[int, int]) -> float:
    cells = np.zeros(COVER_CELLS[::-1], bool)
    for v in views:
        c = np.array(v["corners"])
        cells[np.clip((c[:, 1] * COVER_CELLS[1] / size[1]).astype(int), 0, COVER_CELLS[1] - 1),
              np.clip((c[:, 0] * COVER_CELLS[0] / size[0]).astype(int), 0, COVER_CELLS[0] - 1)] = True
    return float(cells.mean())


def draw_preview(img: np.ndarray, role: str) -> np.ndarray:
    """Live view: the board's corners when it is seen, plus where stored views already cover the image."""
    out = img.copy()
    k = max(1, round(img.shape[1] / 640))
    for v in _load(role)["views"]:
        hull = cv2.convexHull(np.array(v["corners"], np.float32)).astype(np.int32)
        cv2.polylines(out, [hull], True, (0, 200, 255), k)
    c = quick_corners(img)
    if c is not None:
        cv2.drawChessboardCorners(out, PATTERN, c.astype(np.float32).reshape(-1, 1, 2), True)
    return out


def status(role: str) -> dict:
    d = _load(role)
    f = CALIB_DIR / f"{role}_cam.yaml"
    cal = yaml.safe_load(f.read_text()) if f.exists() else None
    return {"camera": role, "n_views": len(d["views"]), "min_views": MIN_VIEWS, "image_size": d["image_size"],
            "coverage": coverage(d["views"], d["image_size"]) if d["views"] else 0.0,
            "calibration": {k: cal.get(k) for k in ("rms_px", "n_views", "image_size", "fx", "fy")} if cal else None}


def capture(role: str, img: np.ndarray) -> dict:
    """Store this frame as a view when the board is fully seen and is not a repeat of a stored view."""
    d = _load(role)
    size = [img.shape[1], img.shape[0]]
    if d["views"] and d["image_size"] != size:
        raise ValueError(f"stored views are {d['image_size']}, the camera now gives {size}: clear the views first")
    c = find_corners(img)
    if c is None:
        return status(role) | {"saved": False, "reason": "board not fully in view"}
    for v in d["views"]:
        if np.abs(np.array(v["corners"]) - c).mean() < MIN_SHIFT_FRAC * size[0]:
            return status(role) | {"saved": False, "reason": "too close to a stored view: move or tilt the board"}
    _dir(role).mkdir(parents=True, exist_ok=True)
    name = f"{max([int(v['file'][:3]) for v in d['views']], default=-1) + 1:03d}.jpg"
    cv2.imwrite(str(_dir(role) / name), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    d["image_size"] = size
    d["views"].append({"file": name, "corners": np.round(c, 2).tolist()})
    (_dir(role) / "views.json").write_text(json.dumps(d))
    return status(role) | {"saved": True, "reason": "saved"}


def clear(role: str) -> dict:
    if _dir(role).exists():
        shutil.rmtree(_dir(role))
    return status(role)


def calibrate(role: str, square_m: float = SQUARE_M) -> dict:
    d = _load(role)
    if len(d["views"]) < MIN_VIEWS:
        raise ValueError(f"need at least {MIN_VIEWS} views, have {len(d['views'])}")
    obj = np.zeros((PATTERN[0] * PATTERN[1], 3), np.float32)
    obj[:, :2] = np.mgrid[0:PATTERN[0], 0:PATTERN[1]].T.reshape(-1, 2) * square_m
    img_pts = [np.array(v["corners"], np.float32).reshape(-1, 1, 2) for v in d["views"]]
    size = tuple(d["image_size"])
    rms, K, dist, rvecs, tvecs = cv2.calibrateCamera([obj] * len(img_pts), img_pts, size, None, None)
    per_view = []
    for o, p, r, t in zip([obj] * len(img_pts), img_pts, rvecs, tvecs):
        proj, _ = cv2.projectPoints(o, r, t, K, dist)
        per_view.append(float(np.sqrt(((proj - p) ** 2).sum(2).mean())))
    out = {"camera": role, "image_size": list(size), "square_m": square_m, "n_views": len(img_pts),
           "rms_px": float(rms), "fx": float(K[0, 0]), "fy": float(K[1, 1]), "cx": float(K[0, 2]),
           "cy": float(K[1, 2]), "hfov_deg": float(np.degrees(2 * np.arctan(size[0] / 2 / K[0, 0]))),
           "K": K.tolist(), "dist": dist.ravel().tolist(), "coverage": coverage(d["views"], size),
           "per_view_px": {v["file"]: e for v, e in zip(d["views"], per_view)}}
    CALIB_DIR.mkdir(exist_ok=True)
    (CALIB_DIR / f"{role}_cam.yaml").write_text(yaml.safe_dump(out, sort_keys=False))
    return out


if __name__ == "__main__":
    r = calibrate(sys.argv[1])
    print(f"{r['camera']}: {r['n_views']} views, rms {r['rms_px']:.2f} px, fx {r['fx']:.0f} fy {r['fy']:.0f}, "
          f"hfov {r['hfov_deg']:.0f} deg, coverage {r['coverage'] * 100:.0f}%")
