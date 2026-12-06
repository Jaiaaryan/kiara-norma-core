"""Real top-down camera (phone running "IP Webcam", JPEG snapshots over HTTP).

1. Calibration from what lies on the desk: the 25 mm checkerboard sheet gives the lens (focal length + k1) and a
   metric plane; the 80 mm ArUco markers are measured on that plane and become the fixture layout (+ their printed
   rotation). The fixture frame is a rigid (no scale) fit of the measured markers onto the configured layout, so the
   frame stays where bench.yaml had it. Result: sim/config/topcam_<bench>.json.
2. Live: every frame -> camera pose from the visible markers (falls back to the calibrated pose when the arms cover
   them) -> rectify the board-top plane -> SIFT match against a top-view template of the board -> board pose
   (centre + yaw in the fixture frame) -> the twin moves the PCB body.

Fixture frame: mm, x right, y back, z up from the marker plane (plate top). Image rectifications: +x right, +y up.
"""
from __future__ import annotations

import json
import math
import threading
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from . import vision

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
FULL_PATTERN = (9, 6)       # inner corners of the 10x7-square desk checkerboard
TEMPLATE_PPM = 8.0          # template / rectification resolution (px per mm)


def calib_path(bench_id: str) -> Path:
    return CONFIG_DIR / f"topcam_{bench_id}.json"


def url_path(bench_id: str) -> Path:
    """Top-camera URL set from the app (Settings -> Top camera): the phone's IP changes with the WiFi."""
    return CONFIG_DIR / f"topcam_url_{bench_id}.txt"


def apply_url(cfg: dict) -> dict:
    p = url_path(cfg.get("bench", {}).get("id", ""))
    cam = cfg.get("cameras", {}).get("overview")
    if not p.exists() or not cam or not cam.get("real"):
        return cfg
    url = p.read_text().strip()
    return {**cfg, "cameras": {**cfg["cameras"], "overview": {**cam, "real": {**cam["real"], "url": url}}}} if url else cfg


def template_path(board_id: str) -> Path:
    return CONFIG_DIR / "templates" / f"{board_id}_top.png"


def fetch(url: str, timeout: float = 3.0) -> np.ndarray:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        data = r.read()
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"no image from {url}")
    return img


# ------------------------------------------------------------------------------------------ checkerboard

def _saddle(g: np.ndarray, r: np.ndarray, e1: np.ndarray, e2: np.ndarray, thr: float = 40) -> bool:
    h, w = g.shape
    q = []
    for a, b in [(1, 1), (-1, 1), (-1, -1), (1, -1)]:
        v = r + 0.3 * a * e1 + 0.3 * b * e2
        x, y = int(round(v[0])), int(round(v[1]))
        if not (3 <= x < w - 3 and 3 <= y < h - 3):
            return False
        q.append(float(g[y - 2:y + 3, x - 2:x + 3].mean()))
    return min(q[0], q[2]) - max(q[1], q[3]) > thr or min(q[1], q[3]) - max(q[0], q[2]) > thr


def _grow(gray: np.ndarray, seed: np.ndarray, e1: np.ndarray) -> dict:
    e2 = np.array([-e1[1], e1[0]])
    found = {(0, 0): seed}
    frontier = [(0, 0)]
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.01)
    hh, ww = gray.shape
    while frontier:
        i, j = frontier.pop()
        for di, dj in [(0, 1), (0, -1), (1, 0), (-1, 0)]:
            k = (i + di, j + dj)
            if k in found:
                continue
            p0 = found[(i, j)]
            s1 = p0 - found[(i, j - 1)] if (i, j - 1) in found else (found[(i, j + 1)] - p0 if (i, j + 1) in found else e1)
            s2 = p0 - found[(i - 1, j)] if (i - 1, j) in found else (found[(i + 1, j)] - p0 if (i + 1, j) in found else e2)
            p = p0 + dj * s1 + di * s2
            if not (12 < p[0] < ww - 12 and 12 < p[1] < hh - 12):
                continue
            r = cv2.cornerSubPix(gray, p.reshape(1, 1, 2).astype(np.float32), (11, 11), (-1, -1), crit).reshape(2)
            if np.linalg.norm(r - p) > 0.2 * np.linalg.norm(s1) or not _saddle(gray, r, s1, s2):
                continue
            found[k] = r.astype(float)
            frontier.append(k)
    return found


def find_checker(gray: np.ndarray, square_mm: float) -> tuple[np.ndarray, np.ndarray] | None:
    """Inner corners of a (partly occluded) checkerboard: OpenCV finds a seed patch, then the grid is grown
    corner by corner (sub-pixel refined, saddle-checked). Returns (board mm [N,2], image px [N,2])."""
    flags = cv2.CALIB_CB_EXHAUSTIVE | cv2.CALIB_CB_ACCURACY
    ok, corners = cv2.findChessboardCornersSB(gray, FULL_PATTERN, flags=flags)
    if ok:      # whole board visible (desk clear): OpenCV's full detection is the most reliable
        nc = FULL_PATTERN[0]
        pts = corners.reshape(-1, 2).astype(float)
        obj = np.array([[(k % nc) * square_mm, (k // nc) * square_mm] for k in range(len(pts))], float)
        H, _ = cv2.findHomography(obj, pts)
        if np.linalg.det(H[:2, :2]) > 0:
            obj[:, 0] *= -1
        return obj, pts
    ok, corners, _ = cv2.findChessboardCornersSBWithMeta(gray, (4, 4), flags=flags | cv2.CALIB_CB_LARGER)
    if not ok:
        return None
    pts = corners.reshape(-1, 2).astype(float)
    D = np.linalg.norm(pts[:, None] - pts[None], axis=2)
    np.fill_diagonal(D, 1e9)
    step = float(np.median(D.min(1)))
    best: dict = {}
    for s0 in range(len(pts)):          # grow from a few seeds, keep the largest grid
        nn = int(np.argmin(D[s0]))
        if abs(D[s0, nn] - step) > 0.15 * step:
            continue
        found = _grow(gray, pts[s0], pts[nn] - pts[s0])
        if len(found) > len(best):
            best = found
        if len(best) >= 30:
            break
    found = best
    if len(found) < 4:
        return None
    obj = np.array([[j * square_mm, i * square_mm] for (i, j) in found], float)
    img = np.array(list(found.values()), float)
    H, inl = cv2.findHomography(obj, img, cv2.RANSAC, 10.0)   # loose: lens distortion bends the grid edges
    if np.linalg.det(H[:2, :2]) > 0:     # make the grid frame right-handed seen from above (camera at +z)
        obj[:, 0] *= -1
    inl = inl.ravel() > 0
    return obj[inl], img[inl]


# ------------------------------------------------------------------------------------------ geometry helpers

def _plane_points(px: np.ndarray, K, dist, R, t, z: float = 0.0) -> np.ndarray:
    """Image px -> points on the plane z (in the frame of R,t: x_cam = R x + t)."""
    n = cv2.undistortPoints(px.reshape(-1, 1, 2).astype(np.float64), K, dist).reshape(-1, 2)
    rays = np.column_stack([n, np.ones(len(n))])          # camera frame
    c = -R.T @ t.reshape(3)                                # camera centre in the frame
    d = (R.T @ rays.T).T
    s = (z - c[2]) / d[:, 2]
    return c + d * s[:, None]


def _rigid2d(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Least-squares rotation + translation (no scale) with dst ~ R src + t."""
    ms, md = src.mean(0), dst.mean(0)
    U, _, Vt = np.linalg.svd((src - ms).T @ (dst - md))
    R = (U @ Vt).T
    if np.linalg.det(R) < 0:
        Vt[-1] *= -1
        R = (U @ Vt).T
    return R, md - R @ ms


marker_corners_mm = vision.marker_corners_mm


# ------------------------------------------------------------------------------------------ calibration

def _lm(fun, x: np.ndarray, iters: int = 80) -> np.ndarray:
    """Tiny Levenberg-Marquardt with a forward-difference Jacobian (no scipy in the image)."""
    lam = 1e-3
    r = fun(x)
    for _ in range(iters):
        J = np.empty((len(r), len(x)))
        for j in range(len(x)):
            e = 1e-6 * max(1.0, abs(x[j]))
            xp = x.copy()
            xp[j] += e
            J[:, j] = (fun(xp) - r) / e
        A, g = J.T @ J, J.T @ r
        while True:
            dx = -np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), g)
            r2 = fun(x + dx)
            if r2 @ r2 < r @ r:
                x, r, lam = x + dx, r2, lam / 3
                break
            lam *= 5
            if lam > 1e9:
                return x
        if np.linalg.norm(dx) < 1e-9 * (1 + np.linalg.norm(x)):
            break
    return x


def calibrate(img: np.ndarray, fixture: dict, square_mm: float = 25.0, prev: dict | None = None, keep_lens: bool = False,
              height_mm: float | None = None) -> dict:
    """One frame of the desk -> lens + camera pose + measured marker layout.

    Joint fit (bundle adjustment on one plane): focal length, k1, k2, camera pose, checker square scale and the 2D
    pose of every visible marker (80 mm squares). The markers sit near the image corners, where they pin the lens
    distortion that the central checkerboard alone cannot. fixture: configured fixture meta (approximate layout).
    height_mm: measured camera height above the marker plane. Looking straight down, focal length and height trade
    off, so a tape-measured height pins f (k1, k2 and the pose are still fitted)."""
    try:
        return _calibrate_checker(img, fixture, square_mm, prev, keep_lens, height_mm)
    except ValueError as e:
        # checkerboard covered (a board or the meter on it): camera pose from the markers alone, lens + marker layout
        # from the previous calibration (fine after the camera was nudged, as long as the sheets stayed put)
        if prev is None or prev.get("image_size") != [img.shape[1], img.shape[0]]:
            raise
        return calibrate_markers(img, prev, str(e))


def calibrate_markers(img: np.ndarray, prev: dict, why: str = "") -> dict:
    """Camera pose only, from the visible ArUco markers (fixture layout + lens of the previous calibration)."""
    h, w = img.shape[:2]
    K, dist = np.array(prev["K"]), np.array(prev["dist"], float)
    layout = {m["id"]: m for m in prev["markers"] if not m.get("inferred")}
    found = vision.detect_markers(img)
    ids = sorted(i for i in found if i in layout)
    if len(ids) < 3:
        raise ValueError(f"{why}; markers only: need >= 3 known markers, saw {sorted(found)}")
    obj = np.ascontiguousarray(np.vstack([np.asarray(vision.marker_corners_mm(layout[i]), float).reshape(4, 3) for i in ids]))
    px = np.ascontiguousarray(np.vstack([found[i] for i in ids]).astype(np.float64).reshape(-1, 2))
    ok, rv, tv = cv2.solvePnP(obj, px, K, dist, flags=cv2.SOLVEPNP_IPPE)
    rv, tv = cv2.solvePnPRefineLM(obj, px, K, dist, rv, tv)
    res = np.linalg.norm(cv2.projectPoints(obj, rv, tv, K, dist)[0].reshape(-1, 2) - px, axis=1)
    rms = float(np.sqrt(np.mean(res ** 2)))
    if rms > 3.0:
        raise ValueError(f"{why}; markers only: rms {rms:.1f}px - did the sheets move?")
    R, _ = cv2.Rodrigues(rv)
    cam_pos = -R.T @ tv.ravel()
    f = K[0, 0]
    return {**{k: prev[k] for k in ("image_size", "K", "dist", "checker_square_mm")},
            "time": time.time(), "rms_checker_px": None, "rms_markers_px": round(rms, 3), "checker_corners": 0,
            "lens": "kept from previous calibration (markers only: checkerboard covered)", "layout_shift_mm": 0.0,
            "R": R.tolist(), "t": tv.ravel().tolist(), "cam_pos_mm": cam_pos.round(2).tolist(),
            "fovy_deg": round(math.degrees(2 * math.atan(h / 2 / f)), 3), "px_per_mm_desk": round(float(f / cam_pos[2]), 3),
            "markers": prev["markers"]}


def _calibrate_checker(img: np.ndarray, fixture: dict, square_mm: float = 25.0, prev: dict | None = None,
                       keep_lens: bool = False, height_mm: float | None = None) -> dict:
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    ch = find_checker(gray, square_mm)
    if ch is None or len(ch[0]) < 20:
        raise ValueError("checkerboard not found (need >= 20 inner corners)")
    obj_c, img_c = ch
    found = vision.detect_markers(img)
    cfg_mk = {m["id"]: m for m in fixture["markers"]}
    ids = sorted(i for i in found if i in cfg_mk)
    if len(ids) < 2:
        raise ValueError(f"need >= 2 configured markers, saw {sorted(found)}")
    # init: pinhole from the checker alone
    obj3 = np.column_stack([obj_c, np.zeros(len(obj_c))]).astype(np.float32)
    K0 = np.array([[0.85 * w, 0, w / 2], [0, 0.85 * w, h / 2], [0, 0, 1]])
    flags = (cv2.CALIB_USE_INTRINSIC_GUESS | cv2.CALIB_FIX_PRINCIPAL_POINT | cv2.CALIB_FIX_ASPECT_RATIO
             | cv2.CALIB_ZERO_TANGENT_DIST | cv2.CALIB_FIX_K1 | cv2.CALIB_FIX_K2 | cv2.CALIB_FIX_K3)
    # the lens (f, k1, k2) is only observable with the whole checkerboard in view (an arm or the board on it lets
    # focal length and camera height trade off): otherwise keep the lens of the previous calibration
    full = len(obj_c) >= FULL_PATTERN[0] * FULL_PATTERN[1]
    fix_lens = (keep_lens or not full or height_mm) and prev is not None and prev.get("image_size") == [w, h]
    if fix_lens:
        K, dist = np.array(prev["K"]), np.array(prev["dist"], float)
        _, rv0, tv0 = cv2.solvePnP(obj3, img_c.astype(np.float32), K, dist)
        rv, tv = [rv0], [tv0]
    else:
        _, K, dist, rv, tv = cv2.calibrateCamera([obj3], [img_c.astype(np.float32)], (w, h), K0, np.zeros(5), flags=flags)
    Rc, _ = cv2.Rodrigues(rv[0])
    mk0 = []
    for i in ids:
        p = _plane_points(found[i], K, dist, Rc, tv[0].ravel())[:, :2]
        up = (p[0] + p[1]) / 2 - (p[3] + p[2]) / 2
        mk0 += [*p.mean(0), math.atan2(-up[0], up[1])]
    S = cfg_mk[ids[0]]["size"] * 1000 / 2
    loc = np.array([[-S, S], [S, S], [S, -S], [-S, -S]])
    obs = np.vstack([img_c] + [found[i] for i in ids])

    def model(x):
        f, k1, k2, rvec, tvec, sc = x[0], x[1], x[2], x[3:6], x[6:9], x[9]
        M = x[10:].reshape(-1, 3)
        P = [np.column_stack([obj_c * sc, np.zeros(len(obj_c))])]
        for cx, cy, th in M:
            c, sn = math.cos(th), math.sin(th)
            P.append(np.column_stack([cx + c * loc[:, 0] - sn * loc[:, 1], cy + sn * loc[:, 0] + c * loc[:, 1], np.zeros(4)]))
        Kx = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]])
        pr, _ = cv2.projectPoints(np.vstack(P), rvec, tvec, Kx, np.array([k1, k2, 0, 0, 0.0]))
        return pr.reshape(-1, 2)

    x0 = np.r_[K[0, 0], dist[0], dist[1], rv[0].ravel(), tv[0].ravel(), 1.0, mk0]
    if fix_lens and height_mm:
        f, y = x0[0], x0[1:]
        for _ in range(6):      # fit everything but f, then scale f so the camera sits at the measured height
            y = _lm(lambda y: (model(np.r_[f, y]) - obs).ravel(), y)
            Rh, _ = cv2.Rodrigues(y[2:5])
            f *= height_mm / abs((-Rh.T @ y[5:8])[2])
        x = np.r_[f, y]
    elif fix_lens:
        lens = x0[:3].copy()
        x = np.r_[lens, _lm(lambda y: (model(np.r_[lens, y]) - obs).ravel(), x0[3:])]
    else:
        x = _lm(lambda x: (model(x) - obs).ravel(), x0)
    res = np.linalg.norm(model(x) - obs, axis=1)
    if not (0.3 * w < x[0] < 3 * w) or float(np.sqrt(np.mean(res ** 2))) > 0.8:   # e.g. the board lies on the checker
        # a camera looking straight down can't tell focal length from height (f runs off to 0): keep the old lens
        if not fix_lens and prev is not None and prev.get("image_size") == [w, h]:
            return _calibrate_checker(img, fixture, square_mm, prev, keep_lens=True)
        raise ValueError(f"calibration rejected - clear the checkerboard (f={x[0]:.0f}px, rms={np.sqrt(np.mean(res ** 2)):.1f}px)")
    nc = len(obj_c)
    f, k1, k2, sc = x[0], x[1], x[2], x[9]
    K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]])
    dist = np.array([k1, k2, 0, 0, 0.0])
    Rc, _ = cv2.Rodrigues(x[3:6])
    tc = x[6:9]
    M = x[10:].reshape(-1, 3)
    meas = {i: (np.array(m[:2]), m[2]) for i, m in zip(ids, M)}

    # checker plane -> fixture frame: rigid fit of the measured centres onto the configured layout (coarse), then
    # square the axes up with the printed markers (mean marker rotation -> nearest multiple of 90 deg) and keep the
    # configured centroid. The frame stays where bench.yaml had it, aligned with the sheets on the desk.
    src = np.array([meas[i][0] for i in ids])
    dst = np.array([[cfg_mk[i]["center"][0] * 1000, cfg_mk[i]["center"][1] * 1000] for i in ids])
    R2, _ = _rigid2d(src, dst)
    rot0 = math.atan2(R2[1, 0], R2[0, 0])
    mrot = np.array([meas[i][1] + rot0 for i in ids])
    mean_rot = math.atan2(np.sin(mrot).mean(), np.cos(mrot).mean())
    snap = round(mean_rot / (math.pi / 2)) * (math.pi / 2)
    rot2 = rot0 + (snap - mean_rot)
    R2 = np.array([[math.cos(rot2), -math.sin(rot2)], [math.sin(rot2), math.cos(rot2)]])
    t2 = dst.mean(0) - R2 @ src.mean(0)
    fit_err = float(np.linalg.norm(src @ R2.T + t2 - dst, axis=1).max())
    markers = {}
    for i in ids:
        c = R2 @ meas[i][0] + t2
        rot = (math.degrees(meas[i][1] + rot2) + 180) % 360 - 180
        rot = 180.0 if abs(abs(rot) - 180) < 1e-6 else rot
        markers[i] = {"id": i, "center": [round(c[0] / 1000, 5), round(c[1] / 1000, 5)],
                      "size": cfg_mk[i]["size"], "rot_deg": round(rot, 2)}
    # markers hidden under an arm: from an earlier calibration, else a guess (flagged, not used for pose)
    for i in cfg_mk:
        if i in markers:
            continue
        old = next((m for m in (prev or {}).get("markers", []) if m["id"] == i and not m.get("inferred")), None)
        if old:
            markers[i] = {**old, "from_previous": True}
        else:   # affine map configured -> measured layout (from >= 3 markers), applied to the hidden one
            c = np.array(cfg_mk[i]["center"]) * 1000
            if len(ids) >= 3:
                Aff = cv2.estimateAffine2D(dst, src @ R2.T + t2, method=cv2.LMEDS)[0]
                c = Aff[:, :2] @ c + Aff[:, 2]
            markers[i] = {"id": i, "center": [round(c[0] / 1000, 5), round(c[1] / 1000, 5)], "size": cfg_mk[i]["size"],
                          "rot_deg": float(np.median([m["rot_deg"] for m in markers.values()])), "inferred": True}
    # camera pose in the fixture frame: x_fx = A x_chk + T
    A = np.eye(3)
    A[:2, :2] = R2
    T = np.array([t2[0], t2[1], 0.0])
    R_fx = Rc @ A.T
    t_fx = tc - R_fx @ T
    cam_pos = -R_fx.T @ t_fx
    return {
        "time": time.time(), "image_size": [w, h], "K": K.tolist(), "dist": dist.tolist(),
        "rms_checker_px": round(float(np.sqrt(np.mean(res[:nc] ** 2))), 3),
        "rms_markers_px": round(float(np.sqrt(np.mean(res[nc:] ** 2))), 3),
        "checker_corners": int(nc), "lens": f"f from the measured height ({height_mm:.0f} mm)" if height_mm else "kept from previous calibration" if fix_lens else "fitted", "checker_square_mm": round(float(square_mm * sc), 3),
        "layout_shift_mm": round(fit_err, 1),
        "R": R_fx.tolist(), "t": t_fx.tolist(), "cam_pos_mm": cam_pos.round(2).tolist(),
        "fovy_deg": round(math.degrees(2 * math.atan(h / 2 / f)), 3),
        "px_per_mm_desk": round(float(f / cam_pos[2]), 3),
        "markers": [markers[i] for i in sorted(markers)],
    }


def camera_view(cal: dict) -> dict:
    """Twin camera (scene meta form) in the fixture frame (m): pos, look_at, up, fovy."""
    R = np.array(cal["R"])
    c = np.array(cal["cam_pos_mm"]) / 1000
    fwd, down = R[2], R[1]               # rows of R = camera axes in the fixture frame
    return {"pos": c.tolist(), "look_at": (c + fwd * c[2] / max(0.2, -fwd[2])).tolist(), "up": (-down).tolist(),
            "fovy_deg": cal["fovy_deg"], "resolution": cal["image_size"]}


# ------------------------------------------------------------------------------------------ live pose

def pose_from_markers(img: np.ndarray, cal: dict) -> tuple[np.ndarray, np.ndarray, list[int]]:
    """Camera pose (R, t: x_cam = R x_fx + t). Refined from the visible markers when >= 2 are seen and the result
    agrees with the calibration (an arm may cover some), else the calibrated pose."""
    K, dist = np.array(cal["K"]), np.array(cal["dist"])
    R0, t0 = np.array(cal["R"]), np.array(cal["t"])
    found = vision.detect_markers(img)
    obj, imgp, used = [], [], []
    for mk in cal["markers"]:
        if mk["id"] in found and not mk.get("inferred"):
            obj += marker_corners_mm(mk).tolist()
            imgp += found[mk["id"]].tolist()
            used.append(mk["id"])
    if len(used) >= 2:
        rv0, _ = cv2.Rodrigues(R0)
        ok, rv, tv = cv2.solvePnP(np.array(obj), np.array(imgp), K, dist, rv0.copy(), t0.reshape(3, 1).copy(),
                                  useExtrinsicGuess=True, flags=cv2.SOLVEPNP_ITERATIVE)
        if ok:
            R, _ = cv2.Rodrigues(rv)
            t = tv.reshape(3)
            if np.linalg.norm((-R.T @ t) - (-R0.T @ t0)) < 30:     # camera bumped by < 3 cm: trust it
                return R, t, used
    return R0, t0, []


def rectify(img: np.ndarray, cal: dict, R: np.ndarray, t: np.ndarray, z_mm: float, extent_mm: tuple,
            ppm: float = TEMPLATE_PPM) -> np.ndarray:
    """Ortho view of the plane z=z_mm, extent (x0, x1, y0, y1) in fixture mm; +y up in the output."""
    K, dist = np.array(cal["K"]), np.array(cal["dist"])
    x0, x1, y0, y1 = extent_mm
    W, H = int(round((x1 - x0) * ppm)), int(round((y1 - y0) * ppm))
    u, v = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    X = x0 + (u + 0.5) / ppm
    Y = y1 - (v + 0.5) / ppm
    P = np.stack([X, Y, np.full_like(X, z_mm)], -1).reshape(-1, 3).astype(np.float64)
    rv, _ = cv2.Rodrigues(R)
    proj, _ = cv2.projectPoints(P, rv, t, K, dist)
    m = proj.reshape(H, W, 2).astype(np.float32)
    return cv2.remap(img, m[..., 0], m[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))


class BoardMatcher:
    """SIFT match of a board top-view template (TEMPLATE_PPM px/mm, board frame: origin bottom-left, +y up,
    template pixel (0,0) = board (0, size_y)) directly against the camera image. Matched image points are cast onto
    the board-top plane (lens model + camera pose), then a rigid 2D fit (RANSAC) gives the board pose."""

    MATCH_PPM = 4.0      # the camera sees the desk at ~4 px/mm: match the template at that scale

    def __init__(self, template: np.ndarray, board_size_mm: tuple[float, float]):
        self.sift = cv2.SIFT_create(nfeatures=3000)
        k = self.MATCH_PPM / TEMPLATE_PPM
        g = cv2.cvtColor(cv2.resize(template, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        self.size = board_size_mm
        kp, self.des = self.sift.detectAndCompute(g, None)
        self.tmm = np.array([[p.pt[0] / self.MATCH_PPM, self.size[1] - p.pt[1] / self.MATCH_PPM] for p in kp])
        self.matcher = cv2.BFMatcher(cv2.NORM_L2)

    def match(self, img: np.ndarray, cal: dict, R: np.ndarray, t: np.ndarray, z_mm: float,
              roi: tuple[int, int, int, int] | None = None) -> dict | None:
        """roi: (x0, y0, x1, y1) image px to search (tracking), else the whole frame."""
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        ox = oy = 0
        if roi is not None:
            x0, y0, x1, y1 = roi
            gray, ox, oy = gray[y0:y1, x0:x1], x0, y0
        kp, des = self.sift.detectAndCompute(gray, None)
        if des is None or len(kp) < 8 or self.des is None:
            return None
        pairs = self.matcher.knnMatch(self.des, des, k=2)
        good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < 0.75 * n.distance]
        if len(good) < 8:
            return None
        K, dist = np.array(cal["K"]), np.array(cal["dist"])
        px = np.array([[kp[m.trainIdx].pt[0] + ox, kp[m.trainIdx].pt[1] + oy] for m in good])
        dst = _plane_points(px, K, dist, R, t, z_mm)[:, :2]
        src = self.tmm[[m.queryIdx for m in good]]
        A, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=1.0, maxIters=4000)
        if A is None:
            return None
        inl = inl.ravel() > 0
        n_in = int(inl.sum())
        scale = math.hypot(A[0, 0], A[1, 0])
        if n_in < 10 or not (0.93 < scale < 1.07):
            return None
        R2, t2 = _rigid2d(src[inl], dst[inl])          # the template is metric: no scale
        res = np.linalg.norm(src[inl] @ R2.T + t2 - dst[inl], axis=1)
        c = R2 @ np.array([self.size[0] / 2, self.size[1] / 2]) + t2
        yaw = math.degrees(math.atan2(R2[1, 0], R2[0, 0]))
        corners = np.array([[0, 0], [self.size[0], 0], [self.size[0], self.size[1]], [0, self.size[1]]]) @ R2.T + t2
        return {"cx_mm": float(c[0]), "cy_mm": float(c[1]), "yaw_deg": float(yaw), "inliers": n_in,
                "matches": len(good), "scale": round(scale, 4), "resid_mm": round(float(np.median(res)), 3),
                "corners_mm": corners.round(2).tolist(),
                "bbox_px": [float(px[inl, 0].min()), float(px[inl, 1].min()), float(px[inl, 0].max()), float(px[inl, 1].max())]}


def make_template(img: np.ndarray, cal: dict, z_mm: float, corners_fx_mm: np.ndarray, board_size_mm) -> np.ndarray:
    """Cut the board out of a frame: corners (fixture mm, board order BL, BR, TR, TL) -> metric top view."""
    W, H = board_size_mm
    ppm = TEMPLATE_PPM
    dst = np.array([[0, H], [W, H], [W, 0], [0, 0]], float) * ppm     # template px of BL, BR, TR, TL
    # rectify a generous area, then warp the quad
    x0, y0 = corners_fx_mm.min(0) - 5
    x1, y1 = corners_fx_mm.max(0) + 5
    R, t = np.array(cal["R"]), np.array(cal["t"])
    rect = rectify(img, cal, R, t, z_mm, (x0, x1, y0, y1), ppm)
    src = np.array([[(x - x0) * ppm, (y1 - y) * ppm] for x, y in corners_fx_mm], float)
    M = cv2.getPerspectiveTransform(src.astype(np.float32), dst.astype(np.float32))
    return cv2.warpPerspective(rect, M, (int(round(W * ppm)), int(round(H * ppm))))


# ------------------------------------------------------------------------------------------ multimeter

def find_dmm(img: np.ndarray, min_area: int = 8000) -> tuple[int, int, int, int] | None:
    """Bounding box (x0, y0, x1, y1) of the handheld meter's orange holster in a top-cam frame (largest orange
    blob). The meter may stick out of the frame: the box is whatever part is visible."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (3, 110, 110), (22, 255, 255))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(m)
    if n < 2:
        return None
    k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    x, y, w, h, a = st[k]
    if a < min_area:
        return None
    return int(x), int(y), int(x + w), int(y + h)


def dmm_crop(img: np.ndarray, box: tuple[int, int, int, int], max_side: int = 512) -> np.ndarray:
    """Crop of the meter for the AI reader. <= 512 px keeps it a cheap low-detail image."""
    x0, y0, x1, y1 = box
    c = img[y0:y1, x0:x1]
    s = max_side / max(c.shape[:2])
    return cv2.resize(c, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else c


class FrameStream:
    """MJPEG reader for fast meter crops (IP Webcam: /video ~20 fps vs /shot.jpg ~2 fps). Runs only while someone
    asks for frames: it stops itself after `idle_s` without a request."""

    def __init__(self, url: str, idle_s: float = 5.0):
        self.url, self.idle_s = url, idle_s
        self.frame: np.ndarray | None = None
        self.t = 0.0
        self.asked = 0.0
        self.thread: threading.Thread | None = None

    def latest(self, max_age: float = 0.3, wait: float = 3.0) -> np.ndarray | None:
        self.asked = time.time()
        if not (self.thread and self.thread.is_alive()):
            self.thread = threading.Thread(target=self._run, daemon=True, name="topcam-stream")
            self.thread.start()
        t0 = time.time()
        while time.time() - t0 < wait:
            if self.frame is not None and time.time() - self.t < max_age:
                return self.frame
            time.sleep(0.02)
        return None

    def _run(self):
        cap = cv2.VideoCapture(self.url)
        try:
            while cap.isOpened() and time.time() - self.asked < self.idle_s:
                ok, img = cap.read()
                if not ok:
                    break
                self.frame, self.t = img, time.time()
        finally:
            cap.release()
            self.frame = None


# ------------------------------------------------------------------------------------------ live tracker

class TopCamTracker:
    """Background thread: grab -> board pose -> sim.set_board_pose_fixture(). Thread-safe status for the API."""

    def __init__(self, sim):
        self.sim = sim
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.running = False
        self.follow = True               # move the twin's board with the measurement
        self.last_jpeg: bytes | None = None
        self.last_t = 0.0
        self.status: dict = {"state": "idle"}
        self.cal: dict | None = None
        self.matcher: BoardMatcher | None = None
        self.hist: list[dict] = []
        self.roi: tuple | None = None
        self.reload()

    # config -------------------------------------------------------------
    def cfg(self) -> dict | None:
        return self.sim.cfg["cameras"].get("overview", {}).get("real")

    def reload(self):
        bid = self.sim.cfg["bench"]["id"]
        p = calib_path(bid)
        self.cal = json.loads(p.read_text()) if p.exists() else None
        tp = template_path(self.sim.board["id"])
        self.matcher = None
        if tp.exists():
            tmpl = cv2.imread(str(tp))
            self.matcher = BoardMatcher(tmpl, tuple(self.sim.board["size"]))
        self.hist.clear()
        self.others = None           # other boards' matchers, built lazily (auto-detect)
        self.miss = 0
        self.extra: dict[str, dict] = {}   # other boards seen on the desk (shown in the twin, visual only)
        self.extra_i = 0
        self.sim.extra_boards = []

    def _other_matchers(self) -> list:
        """Every other board with a top template: tried when the current board is not on the desk."""
        if self.others is None:
            from .boards import load_board
            self.others = []
            for tp in sorted((CONFIG_DIR / "templates").glob("*_top.png")):
                bid = tp.name[: -len("_top.png")]
                if bid == self.sim.board["id"]:
                    continue
                try:
                    self.others.append((bid, BoardMatcher(cv2.imread(str(tp)), tuple(load_board(bid)["size"]))))
                except Exception:
                    pass
        return self.others

    def _detect_other(self, img, R, t) -> dict | None:
        """Current board lost for a few frames: try one other board per frame; on a hit load it into the twin."""
        others = self._other_matchers()
        if not others or self.miss < 3 or any(c.traj is not None for c in self.sim.ctrl.values()):
            return None
        bid, m = others[self.miss % len(others)]
        hit = m.match(img, self.cal, R, t, self.board_z_mm())   # z of the current board: close enough to find it
        if hit is None or hit["inliers"] < 15:
            return None
        self.sim.log("topcam", f"board detected: {bid} ({hit['inliers']} inliers) -> twin")
        self.sim.load(bid)
        self.reload()
        return hit

    def _track_extra(self, img, R, t, main: dict | None):
        """One other board template per frame on the whole image: boards lying next to the DUT show up in the 3D
        scene (no physics, no pads). Gone after 10 s without a hit."""
        others = self._other_matchers()
        now = time.time()
        if others:
            bid, m = others[self.extra_i % len(others)]
            self.extra_i += 1
            hit = m.match(img, self.cal, R, t, self.board_z_mm())
            far = main is None or math.hypot(hit["cx_mm"] - main["cx_mm"], hit["cy_mm"] - main["cy_mm"]) > 20 if hit else False
            if hit is not None and hit["inliers"] >= 15 and far:
                self.extra[bid] = {"id": bid, "cx_mm": round(hit["cx_mm"], 2), "cy_mm": round(hit["cy_mm"], 2),
                                   "yaw_deg": round(hit["yaw_deg"], 2), "t": now}
        self.extra = {k: v for k, v in self.extra.items() if now - v["t"] < 10 and k != self.sim.board["id"]}
        self.sim.extra_boards = list(self.extra.values()) if self.sim.camera_source == "real" else []

    def board_z_mm(self) -> float:
        fx = self.sim.meta["fixture"]
        return (self.sim.meta["board"]["top_z"] - fx["top_z"]) * 1000

    # thread -------------------------------------------------------------
    def start(self):
        if self.running or not self.cfg():
            return
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True, name="topcam")
        self.thread.start()

    def stop(self):
        self.running = False

    def grab(self) -> np.ndarray:
        c = self.cfg()
        img = fetch(c["url"])
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        with self.lock:
            self.last_jpeg = buf.tobytes()
            self.last_t = time.time()
        return img

    def _loop(self):
        while self.running:
            t0 = time.time()
            c = self.cfg()
            if not c or self.sim.camera_source != "real":   # no real top camera / twin mode: idle
                self.status = {"state": "idle" if c else "twin", "t": time.time()}
                self.hist.clear()
                self.roi = None
                time.sleep(1.0)
                continue
            period = 1.0 / float(c.get("hz", 3))
            try:
                img = self.grab()
                self.process(img)
            except Exception as e:  # camera offline etc. - keep trying
                self.status = {**self.status, "state": "error", "error": str(e), "t": time.time()}
            time.sleep(max(0.05, period - (time.time() - t0)))

    def process(self, img: np.ndarray) -> dict:
        if self.cal is None:
            self.status = {"state": "uncalibrated", "t": time.time()}
            return self.status
        R, t, used = pose_from_markers(img, self.cal)
        st = {"state": "ok", "t": time.time(), "markers_used": used, "cam_pos_mm": (-R.T @ t).round(1).tolist()}
        if self.matcher is None:
            self.miss += 1
            if self._detect_other(img, R, t) is None:
                self.status = {**st, "state": "no_template"}
            return self.status
        z = self.board_z_mm()
        m = None
        h, w = img.shape[:2]
        if self.roi is not None:      # track: search around the last hit first (much faster)
            m = self.matcher.match(img, self.cal, R, t, z, self.roi)
        if m is None:
            m = self.matcher.match(img, self.cal, R, t, z)
        if m is not None:
            x0, y0, x1, y1 = m["bbox_px"]
            pad = 0.6 * max(x1 - x0, y1 - y0)
            self.roi = (int(max(0, x0 - pad)), int(max(0, y0 - pad)), int(min(w, x1 + pad)), int(min(h, y1 + pad)))
        else:
            self.roi = None
        if m is None:
            self.miss += 1
            m = self._detect_other(img, R, t)
        else:
            self.miss = 0
        self._track_extra(img, R, t, m)
        if m is None:
            self.hist.clear()
            self.status = {**st, "state": "board_not_found"}
            return self.status
        self.hist = (self.hist + [m])[-5:]
        # median of the last few (a hand or an arm passing over gives single outliers)
        recent = [h for h in self.hist if abs(h["cx_mm"] - m["cx_mm"]) < 5 and abs(h["cy_mm"] - m["cy_mm"]) < 5]
        med = {k: float(np.median([h[k] for h in recent])) for k in ("cx_mm", "cy_mm", "yaw_deg")}
        st = {**st, "board": {**m, **{k: round(v, 2) for k, v in med.items()}}}
        if self.follow and self.sim.camera_source == "real":
            st["applied"] = self.sim.set_board_pose_fixture(med["cx_mm"], med["cy_mm"], med["yaw_deg"])
        self.status = st
        return st


# ------------------------------------------------------------------------------------------ config hook

def fixture_to_world(cfg: dict, p_mm) -> list[float]:
    fx = cfg["fixture"]
    a = math.radians(fx["yaw_deg"])
    x, y = p_mm[0] / 1000, p_mm[1] / 1000
    z = p_mm[2] / 1000 if len(p_mm) > 2 else 0.0
    return [fx["pos"][0] + x * math.cos(a) - y * math.sin(a), fx["pos"][1] + x * math.sin(a) + y * math.cos(a),
            fx["size"][2] + z]


def apply_calibration(cfg: dict) -> dict:
    """bench config + sim/config/topcam_<bench>.json -> measured marker layout and the overview camera at the
    calibrated pose / FOV, so the twin renders what the real top camera sees."""
    cfg = apply_url(cfg)
    p = calib_path(cfg.get("bench", {}).get("id", ""))
    cam = cfg.get("cameras", {}).get("overview")
    if not p.exists() or not cam or not cam.get("real"):
        return cfg
    cal = json.loads(p.read_text())
    fx = dict(cfg["fixture"])
    fx["markers"] = [{"id": m["id"], "center": m["center"], "size": m["size"], "rot_deg": m.get("rot_deg", 0),
                      **({"inferred": True} if m.get("inferred") else {})} for m in cal["markers"]]
    cfg = {**cfg, "fixture": fx}
    v = camera_view(cal)
    a = math.radians(fx["yaw_deg"])
    rot = lambda d: [d[0] * math.cos(a) - d[1] * math.sin(a), d[0] * math.sin(a) + d[1] * math.cos(a), d[2]]  # noqa: E731
    cam = {**cam, "pos": fixture_to_world(cfg, [c * 1000 for c in v["pos"]]),
           "look_at": fixture_to_world(cfg, [c * 1000 for c in v["look_at"]]),
           "up": rot(v["up"]), "fovy_deg": v["fovy_deg"], "resolution": v["resolution"], "calibrated": True,
           "calibration": {k: cal[k] for k in ("time", "rms_checker_px", "rms_markers_px", "cam_pos_mm", "dist",
                                               "px_per_mm_desk") if k in cal}}
    cfg["cameras"] = {**cfg["cameras"], "overview": cam}
    return cfg
