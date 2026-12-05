"""World camera lens and pose from one frame of the table: the chessboard sheet and the ArUco markers lying on it.

Ported from Bernd Klein's top-camera calibration (branch beklein/pcb-bench-twin, sim/benchsim/topcam.py) and put
into our grid frame. One joint fit (bundle adjustment on one plane) finds the focal length, radial distortion, the
camera pose and the position and turn of every visible marker, all 80 mm squares. The chessboard may be partly
covered (arm, a PCB lying on it): its grid is grown corner by corner from a patch that is seen.

With the pose a pixel maps to a point at any height above the table (cast), not only on it, and the pose can be
refreshed from the markers in any later frame (TableCamera.pose).

How far to trust it: the source camera is a phone looking straight down (fit 0.4 px). Ours is a wide-angle camera
looking at the table at 43 degrees, and one flat target seen once does not pin its lens down: on 2026-12-05 the fit
left 1.4 px (board) and 2.5 px (markers), and the marker layout it gives is no better than the plain homography's.
So the lens is trusted (`lens_ok`) only when board and markers both fit within 0.8 px, the source's own limit, or
when it comes from a multi-view calibration (calibration/world_cam.yaml, Calibrate cameras tab). Then the table
mapping casts pixels through the whole model. Otherwise only the camera's position is used (height correction in
kiara.mapping) and the table-level mapping stays with the homography. The grid layout is never taken from here.

Frames: grid frame as in kiara.markers.grid (origin = centre of the lowest-id marker, +X towards the next one, Z up,
metres). Camera frame: OpenCV. x_cam = R X_grid + t.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import yaml

from kiara.camcal.intrinsics import PATTERN, SQUARE_M
from kiara.config.settings import CALIB_DIR
from kiara.markers.table_tags import MARKER_M, _square, detect

CAMERA_FILE = CALIB_DIR / "world_camera.yaml"
MIN_CORNERS = 20
MAX_RMS_PX = 3.0  # the world camera's frames are soft; a good fit of it is 1.5-2.5 px (the phone in the source: 0.4)
LENS_OK_RMS_PX = 0.8  # a lens fitted from one frame is trusted when board and markers both fit this well (the source's limit)
SHEET_PITCH_M = 0.1485  # centre distance of the two markers printed on one A4 sheet (kiara.printables)
POSE_RMS_PX = 3.0  # a pose from the markers in view is used when it reprojects them this well
POSE_MOVE_M = 0.03  # ... and, with some markers hidden, when the camera is within this of its calibrated place


def cast(px, K, dist, R, t, z: float = 0.0) -> np.ndarray:
    """Image pixels (N, 2) -> points (N, 2) on the plane at height z of the frame of R, t (x_cam = R X + t)."""
    K, R, t = np.asarray(K, float), np.asarray(R, float), np.asarray(t, float).reshape(3)
    n = cv2.undistortPoints(np.asarray(px, np.float64).reshape(-1, 1, 2), K, np.asarray(dist, float)).reshape(-1, 2)
    d = np.column_stack([n, np.ones(len(n))]) @ R  # rays in the frame (rows: R.T @ ray)
    c = -R.T @ t  # camera centre in the frame
    return (c + d * ((z - c[2]) / d[:, 2])[:, None])[:, :2]


def project(xy, K, dist, R, t, z: float = 0.0) -> np.ndarray:
    """Points (N, 2) at height z -> image pixels (N, 2)."""
    xy = np.asarray(xy, np.float64).reshape(-1, 2)
    rv, _ = cv2.Rodrigues(np.asarray(R, float))
    p, _ = cv2.projectPoints(np.column_stack([xy, np.full(len(xy), float(z))]), rv, np.asarray(t, float).reshape(3, 1),
                             np.asarray(K, float), np.asarray(dist, float))
    return p.reshape(-1, 2)


# ------------------------------------------------------------------------------------------ chessboard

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


def _grow(gray: np.ndarray, found: dict[tuple[int, int], np.ndarray]) -> dict[tuple[int, int], np.ndarray]:
    """Extend a patch of chessboard corners {(x, y) lattice index: pixel} over the rest of the board. Each free
    neighbour is predicted through the homography of the corners found so far (so a camera that looks at the table
    at a slant is fine), refined to sub-pixel and kept when it is a saddle point close to the prediction."""
    found = dict(found)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.01)
    hh, ww = gray.shape
    span = max(PATTERN)
    tried: dict[tuple[int, int], int] = {}
    while True:
        keys, pts = np.array(list(found), float), np.array(list(found.values()), float)
        if len(found) >= 6:
            H, _ = cv2.findHomography(keys, pts)
        else:  # too few corners for a homography yet
            A = np.linalg.lstsq(np.column_stack([keys, np.ones(len(keys))]), pts, rcond=None)[0]
            H = np.vstack([A.T, [0, 0, 1.0]])
        lo, hi = keys.min(0), keys.max(0)
        todo = {(i + di, j + dj) for (i, j) in found for di, dj in [(0, 1), (0, -1), (1, 0), (-1, 0)]} - set(found)
        added = False
        for k in sorted(todo):
            if tried.get(k) == len(found) or max(hi[0], k[0]) - min(lo[0], k[0]) >= span \
                    or max(hi[1], k[1]) - min(lo[1], k[1]) >= span:
                continue
            tried[k] = len(found)
            p, px, py = cv2.perspectiveTransform(np.array([[k, (k[0] + 1, k[1]), (k[0], k[1] + 1)]], float), H)[0]
            e1, e2 = px - p, py - p
            step = min(np.linalg.norm(e1), np.linalg.norm(e2))
            if not (12 < p[0] < ww - 12 and 12 < p[1] < hh - 12) or step < 6:
                continue
            win = int(np.clip(0.3 * step, 3, 11))  # the search window stays inside one square
            r = cv2.cornerSubPix(gray, p.reshape(1, 1, 2).astype(np.float32), (win, win), (-1, -1), crit).reshape(2)
            if np.linalg.norm(r - p) > 0.2 * step or not _saddle(gray, r, e1, e2):
                continue
            found[k] = r.astype(float)
            added = True
        if not added:
            return found


def find_checker(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """Inner corners of a (partly covered) chessboard: OpenCV finds the whole board or a patch of it, then the
    patch is grown over the rest of the board.
    Returns (lattice index [N, 2] as (x, y) steps of one square, image px [N, 2]); the lattice is right-handed seen
    from above (the camera is on its +z side), its origin and orientation are otherwise arbitrary."""
    flags = cv2.CALIB_CB_EXHAUSTIVE | cv2.CALIB_CB_ACCURACY
    ok, corners = cv2.findChessboardCornersSB(gray, PATTERN, flags=flags)
    if ok:  # whole board visible: OpenCV's full detection is the most reliable
        pts = corners.reshape(-1, 2).astype(float)
        idx = np.array([[k % PATTERN[0], k // PATTERN[0]] for k in range(len(pts))], float)
    else:
        seeds = []
        for pat in ((4, 4), (3, 3)):  # corners to start from; OpenCV orders them unreliably on a covered board
            ok, corners, _ = cv2.findChessboardCornersSBWithMeta(gray, pat, flags=flags | cv2.CALIB_CB_LARGER)
            if ok:
                seeds += corners.reshape(-1, 2).astype(float).tolist()
        if len(seeds) < 2:
            return None
        seeds = np.array(seeds)
        D = np.linalg.norm(seeds[:, None] - seeds[None], axis=2)
        D[D < 2] = 1e9  # itself, and the same corner found twice
        step = float(np.median(D.min(1)))
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.01)
        best: dict = {}
        for s0 in range(len(seeds)):  # grow from a few seeds, keep the largest grid
            nn = int(np.argmin(D[s0]))
            if abs(D[s0, nn] - step) > 0.15 * step:
                continue
            e1 = seeds[nn] - seeds[s0]
            perp = np.array([-e1[1], e1[0]])
            # the neighbour in the other direction: the nearest other seed that is off the line of e1, else guesses
            # square to e1, shortest first (the rows are foreshortened when the camera looks at a slant)
            off = seeds - seeds[s0]
            dist = np.linalg.norm(off, axis=1)
            side = np.abs(off @ perp) / (np.linalg.norm(e1) * np.maximum(dist, 1e-9))
            near = [off[i] for i in np.argsort(dist) if 0.4 * step < dist[i] < 1.6 * step and side[i] > 0.4][:1]
            for e2 in near + [k * perp for k in (0.5, -0.5, 0.65, -0.65, 0.8, -0.8, 1.0, -1.0, 1.25, -1.25)]:
                p = seeds[s0] + e2
                if not (12 < p[0] < gray.shape[1] - 12 and 12 < p[1] < gray.shape[0] - 12):
                    continue
                win = int(np.clip(0.3 * np.linalg.norm(e2), 3, 11))
                r = cv2.cornerSubPix(gray, p.reshape(1, 1, 2).astype(np.float32), (win, win), (-1, -1), crit).reshape(2)
                if np.linalg.norm(r - p) > 0.12 * np.linalg.norm(e1) or not _saddle(gray, r, e1, r - seeds[s0]):
                    continue
                found = _grow(gray, {(0, 0): seeds[s0], (1, 0): seeds[nn], (0, 1): r.astype(float)})
                if len(found) > len(best):
                    best = found
                break
            if len(best) >= 30:
                break
        if len(best) < 4:
            return None
        idx = np.array(list(best), float)
        pts = np.array(list(best.values()), float)
        _, inl = cv2.findHomography(idx, pts, cv2.RANSAC, 4.0)  # loose: lens distortion bends the grid edges
        idx, pts = idx[inl.ravel() > 0], pts[inl.ravel() > 0]
    H, _ = cv2.findHomography(idx, pts)
    if np.linalg.det(H[:2, :2]) > 0:  # image y points down, so a right-handed lattice maps with a negative determinant
        idx[:, 0] *= -1
    return idx, pts


def _board_lattice(idx: np.ndarray) -> np.ndarray | None:
    """All PATTERN corners as lattice indices [rows, cols, 2], when the seen corners span the whole board."""
    lo, hi = idx.min(0), idx.max(0)
    ext = tuple(int(v) for v in np.round(hi - lo) + 1)
    if ext not in (PATTERN, PATTERN[::-1]):
        return None
    xs, ys = np.arange(lo[0], hi[0] + 0.5), np.arange(lo[1], hi[1] + 0.5)
    if ext == PATTERN:  # columns run along lattice x
        return np.array([[[x, y] for x in xs] for y in ys])
    return np.array([[[x, y] for y in ys] for x in xs])


# ------------------------------------------------------------------------------------------ fit

def _lm(fun, x: np.ndarray, iters: int = 80) -> np.ndarray:
    """Small Levenberg-Marquardt with a forward-difference Jacobian."""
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


@dataclass
class TableCamera:
    K: np.ndarray
    dist: np.ndarray
    R: np.ndarray  # x_cam = R X_grid + t at the time of the calibration
    t: np.ndarray
    image_size: tuple[int, int]
    markers: dict[int, dict] = field(default_factory=dict)  # id -> {"center": [x, y], "angle_deg": a}, grid frame
    board: list | None = None  # all PATTERN inner corners [rows][cols][x, y] in the grid frame, when the board is spanned
    meta: dict = field(default_factory=dict)

    @property
    def centre(self) -> np.ndarray:
        return -self.R.T @ self.t

    def to_grid(self, px, z: float = 0.0, pose: tuple | None = None) -> np.ndarray:
        R, t = pose or (self.R, self.t)
        return cast(px, self.K, self.dist, R, t, z)

    def to_pixel(self, xy, z: float = 0.0, pose: tuple | None = None) -> np.ndarray:
        R, t = pose or (self.R, self.t)
        return project(xy, self.K, self.dist, R, t, z)

    def pose(self, dets: dict[int, np.ndarray], corners: dict[int, np.ndarray]) -> tuple[np.ndarray, np.ndarray, list[int]]:
        """Camera pose now, from the markers in view (corners: id -> 4x2 grid points). Falls back to the calibrated
        pose (used = []) when fewer than two are seen or the solution does not hold up."""
        used = [i for i in sorted(dets) if i in corners]
        if len(used) >= 2:
            obj = np.vstack([np.column_stack([corners[i], np.zeros(4)]) for i in used])
            img = np.vstack([dets[i] for i in used])
            rv0, _ = cv2.Rodrigues(self.R)
            ok, rv, tv = cv2.solvePnP(obj, img, self.K, self.dist, rv0.copy(), self.t.reshape(3, 1).copy(),
                                      useExtrinsicGuess=True, flags=cv2.SOLVEPNP_ITERATIVE)
            if ok:
                R, _ = cv2.Rodrigues(rv)
                t = tv.reshape(3)
                rms = float(np.sqrt(((project(obj[:, :2], self.K, self.dist, R, t) - img) ** 2).sum(1).mean()))
                moved = float(np.linalg.norm(-R.T @ t - self.centre))
                if rms < POSE_RMS_PX and (len(used) == len(corners) or moved < POSE_MOVE_M):
                    return R, t, used
        return self.R, self.t, []

    @classmethod
    def load(cls, path: Path = CAMERA_FILE) -> "TableCamera | None":
        if not path.exists():
            return None
        d = yaml.safe_load(path.read_text())
        return cls(np.array(d["K"]), np.array(d["dist"]), np.array(d["R"]), np.array(d["t"]), tuple(d["image_size"]),
                   {int(i): m for i, m in d["markers"].items()}, d.get("board"), d.get("fit") or {})

    def save(self, path: Path = CAMERA_FILE) -> None:
        path.parent.mkdir(exist_ok=True)
        path.write_text(yaml.safe_dump({
            "description": "World camera lens and pose from one frame of the table (chessboard + ArUco markers, joint "
                           "fit; kiara.camcal.table_camera). x_cam = R X_grid + t, metres, grid frame of "
                           "table_grid.yaml. dist = [k1, k2, 0, 0, 0], principal point at the image centre.",
            "camera": "world", "image_size": list(self.image_size), "K": self.K.tolist(), "dist": self.dist.tolist(),
            "R": self.R.tolist(), "t": self.t.tolist(), "fit": self.meta, "markers": self.markers,
            "board": self.board}, sort_keys=False))


def fit(img: np.ndarray, square_m: float = SQUARE_M, marker_m: float = MARKER_M,
        lens: tuple[np.ndarray, np.ndarray] | None = None, dets: dict[int, np.ndarray] | None = None,
        checker: tuple[np.ndarray, np.ndarray] | None = None, radial: int = 1,
        fit_square: bool = False) -> TableCamera:
    """One frame of the table -> lens + camera pose + marker layout (+ the chessboard's corners) in the grid frame.

    The two lowest marker ids in view define the grid frame.
    lens: (K, dist) from a multi-view chessboard calibration (kiara.camcal.intrinsics); it is kept and only the pose
    and the layout are fitted. Without it the lens is fitted from this one frame: focal length and `radial` (0-2)
    distortion terms, principal point at the image centre, square pixels. One flat target cannot pin down more.
    fit_square: also fit the scale of the chessboard squares against the 80 mm markers. Off by default: both sheets
    come from the same printer, and on a camera that looks at the table at a slant that scale trades against the
    distortion (2026-12-05: with it free, the two markers of one sheet came out 3.7 mm closer than printed).
    dets / checker: detections to use instead of looking for them in img (tests)."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    ch = checker or find_checker(gray)
    if ch is None or len(ch[0]) < MIN_CORNERS:
        raise ValueError(f"chessboard not found: need at least {MIN_CORNERS} inner corners in view "
                         f"(saw {0 if ch is None else len(ch[0])})")
    idx, img_c = ch
    obj_c = idx * square_m
    found = detect(img) if dets is None else dets
    ids = sorted(found)
    if len(ids) < 2:
        raise ValueError(f"need at least two markers in view, saw {ids}")
    # start: pinhole from the chessboard alone
    obj3 = np.column_stack([obj_c, np.zeros(len(obj_c))]).astype(np.float32)
    if lens is not None:
        K, dist = np.array(lens[0], float), np.r_[np.ravel(lens[1]).astype(float), np.zeros(5)][:5]
        radial = 0
        _, rv0, tv0 = cv2.solvePnP(obj3, img_c.astype(np.float32), K, dist)
    else:
        K0 = np.array([[0.85 * w, 0, w / 2], [0, 0.85 * w, h / 2], [0, 0, 1]])
        flags = (cv2.CALIB_USE_INTRINSIC_GUESS | cv2.CALIB_FIX_PRINCIPAL_POINT | cv2.CALIB_FIX_ASPECT_RATIO
                 | cv2.CALIB_ZERO_TANGENT_DIST | cv2.CALIB_FIX_K1 | cv2.CALIB_FIX_K2 | cv2.CALIB_FIX_K3)
        _, K, _, rv, tv = cv2.calibrateCamera([obj3], [img_c.astype(np.float32)], (w, h), K0, np.zeros(5), flags=flags)
        dist, rv0, tv0 = np.zeros(5), rv[0], tv[0]
    Rc, _ = cv2.Rodrigues(rv0)
    mk0 = []
    for i in ids:
        p = cast(found[i], K, dist, Rc, tv0)
        up = (p[0] + p[1]) / 2 - (p[3] + p[2]) / 2
        mk0 += [*p.mean(0), math.atan2(-up[0], up[1])]
    loc = _square(marker_m)
    obs = np.vstack([img_c] + [found[i] for i in ids])
    aspect = K[1, 1] / K[0, 0]

    def camera(x):
        return (np.array([[x[0], 0, K[0, 2]], [0, x[0] * aspect, K[1, 2]], [0, 0, 1.0]]),
                np.r_[x[1], x[2], dist[2:]])

    def model(x):
        P = [np.column_stack([obj_c * x[9], np.zeros(len(obj_c))])]
        for cx, cy, th in x[10:].reshape(-1, 3):
            c, s = math.cos(th), math.sin(th)
            P.append(np.column_stack([cx + c * loc[:, 0] - s * loc[:, 1], cy + s * loc[:, 0] + c * loc[:, 1], np.zeros(4)]))
        pr, _ = cv2.projectPoints(np.vstack(P), x[3:6], x[6:9], *camera(x))
        return pr.reshape(-1, 2)

    def solve(x0):
        free = np.ones(len(x0), bool)
        free[:3] = [lens is None, lens is None and radial >= 1, lens is None and radial >= 2]
        free[9] = fit_square

        def full(y):
            x = x0.copy()
            x[free] = y
            return x

        return full(_lm(lambda y: (model(full(y)) - obs).ravel(), x0[free]))

    x = solve(np.r_[K[0, 0], dist[0], dist[1], np.ravel(rv0), np.ravel(tv0), 1.0, mk0])
    res = np.linalg.norm(model(x) - obs, axis=1)
    bad = res[:len(obj_c)] > max(2.0, 4 * float(np.median(res)))  # a board corner found on something else
    if bad.any() and (~bad).sum() >= MIN_CORNERS:
        idx, img_c, obj_c = idx[~bad], img_c[~bad], obj_c[~bad]
        obs = np.vstack([img_c] + [found[i] for i in ids])
        x = solve(x)
        res = np.linalg.norm(model(x) - obs, axis=1)
    rms = float(np.sqrt(np.mean(res ** 2)))
    if not (0.2 * w < x[0] < 3 * w) or rms > MAX_RMS_PX:
        raise ValueError(f"camera fit rejected (f = {x[0]:.0f} px, rms {rms:.2f} px, limit {MAX_RMS_PX} px): the "
                         "chessboard and the markers must lie flat with at least 20 board corners in view")
    nc = len(obj_c)
    K, dist = camera(x)
    Rc, _ = cv2.Rodrigues(x[3:6])
    tc = x[6:9]
    M = dict(zip(ids, x[10:].reshape(-1, 3)))
    # fit plane -> grid frame: origin at the lowest-id marker, +X towards the next one
    o = M[ids[0]][:2]
    d = M[ids[1]][:2] - o
    turn = math.atan2(d[1], d[0])
    back = np.array([[math.cos(turn), math.sin(turn)], [-math.sin(turn), math.cos(turn)]])  # rotation by -turn
    A = np.eye(3)
    A[:2, :2] = back
    R = Rc @ A.T
    t = Rc @ np.r_[o, 0.0] + tc
    centre = -R.T @ t
    if centre[2] <= 0:
        raise ValueError("camera fit rejected: the camera came out below the table")
    markers = {i: {"center": [float(v) for v in back @ (m[:2] - o)],
                   "angle_deg": float((math.degrees(m[2] - turn) + 180) % 360 - 180)} for i, m in M.items()}
    lattice = _board_lattice(idx)
    board = None if lattice is None else ((lattice * square_m * x[9] - o) @ back.T).tolist()
    mid = np.mean([m["center"] for m in markers.values()], axis=0)
    px_per_mm = float(np.linalg.norm(np.diff(project([mid, mid + [0.01, 0.0]], K, dist, R, t), axis=0)) / 10)
    # the print puts two markers on one A4 sheet, centres SHEET_PITCH_M apart: a check that needs no ruler
    pairs = {f"{a}-{b}": round(float(np.linalg.norm(np.subtract(markers[a]["center"], markers[b]["center"])) * 1000), 1)
             for a, b in zip(ids[::2], ids[1::2]) if a % 2 == 0 and b == a + 1}
    meta = {"rms_checker_px": round(float(np.sqrt(np.mean(res[:nc] ** 2))), 3),
            "rms_markers_px": round(float(np.sqrt(np.mean(res[nc:] ** 2))), 3), "checker_corners": int(nc),
            "lens": "multi-view calibration" if lens is not None else f"this frame (f, {radial} radial term(s))",
            "checker_square_mm": round(float(square_m * x[9] * 1000), 3), "markers_used": ids,
            "centre_m": [round(float(v), 4) for v in centre],
            "hfov_deg": round(math.degrees(2 * math.atan(w / 2 / K[0, 0])), 2),
            "tilt_below_horizon_deg": round(math.degrees(math.asin(min(1.0, abs((R.T @ [0, 0, 1.0])[2])))), 1),
            "lens_ok": bool(lens is not None or max(np.sqrt(np.mean(res[:nc] ** 2)), np.sqrt(np.mean(res[nc:] ** 2))) <= LENS_OK_RMS_PX),
            "px_per_mm_table": round(px_per_mm, 2), "sheet_pair_mm": pairs, "sheet_pair_printed_mm": SHEET_PITCH_M * 1000}
    return TableCamera(K, dist, R, t, (w, h), markers, board, meta)
