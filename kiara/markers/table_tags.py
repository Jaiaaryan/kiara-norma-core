"""Table-plane geometry from the printed ArUco markers (DICT_4X4_50, 80 mm squares) seen by the world camera.

The markers lie flat on the table but where exactly is not known. Every marker is a square of known size, so the
16 corners fix the table plane in metres up to a rotation and offset: fit_plane() jointly finds the homography
image -> plane and each marker's position and turn on the plane (alternating: map corners with H, fit each marker's
square to them, refit H from all corners to the fitted squares). The plane frame has marker `ref` at the origin.

From that homography the camera's focal length and pose relative to the table follow (square pixels, principal
point at the image centre, no lens distortion: approximations until the chessboard intrinsics exist). With the
pose, a pixel can be mapped to a point at any height above the table, not only on it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

DICT = cv2.aruco.DICT_4X4_50
MARKER_M = 0.080


def detect(img: np.ndarray, upscale: int | None = None) -> dict[int, np.ndarray]:
    """Marker id -> 4x2 corner pixels (TL, TR, BR, BL of the printed marker), sub-pixel refined.
    Small frames (< 1000 px wide) are upscaled 2x first, which helps markers only ~20 px across."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    upscale = upscale or (2 if gray.shape[1] < 1000 else 1)
    big = cv2.resize(gray, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    corners, ids, _ = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(DICT), params).detectMarkers(big)
    if ids is None:
        return {}
    return {int(i): c.reshape(4, 2).astype(float) / upscale for i, c in zip(ids.ravel(), corners)}


def _square(size: float) -> np.ndarray:
    h = size / 2  # marker-local corners, TL TR BR BL, in a right-handed plane frame (x right, y up on the print)
    return np.array([[-h, h], [h, h], [h, -h], [-h, -h]])


def _rigid(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """R, t minimising |R src + t - dst| (2-D Procrustes, no reflection)."""
    cs, cd = src.mean(0), dst.mean(0)
    u, _, vt = np.linalg.svd((src - cs).T @ (dst - cd))
    d = np.sign(np.linalg.det(vt.T @ u.T))
    R = vt.T @ np.diag([1, d]) @ u.T
    return R, cd - R @ cs


def _apply(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    return cv2.perspectiveTransform(np.asarray(pts, float).reshape(-1, 1, 2), H).reshape(-1, 2)


@dataclass
class TablePlane:
    H: np.ndarray  # image pixel -> plane metres
    markers: dict[int, dict]  # id -> {"center": [x, y], "angle_deg": a, "corners_px": 4x2}
    image_size: tuple[int, int]
    corner_rms_mm: float
    ref: int
    camera: dict = field(default_factory=dict)

    def to_plane(self, u: float, v: float) -> tuple[float, float]:
        x, y = _apply(self.H, [[u, v]])[0]
        return float(x), float(y)

    def to_pixel(self, x: float, y: float) -> tuple[float, float]:
        u, v = _apply(np.linalg.inv(self.H), [[x, y]])[0]
        return float(u), float(v)

    def to_plane_at_height(self, u: float, v: float, h: float) -> tuple[float, float]:
        """Plane (x, y) under a point seen at pixel (u, v) that is h metres above the table (parallax-corrected)."""
        K, R, t = (np.array(self.camera[k]) for k in ("K", "R", "t"))  # x_cam = R X + t, X in plane frame (z up)
        ray = R.T @ np.linalg.solve(K, [u, v, 1.0])
        c = -R.T @ t  # camera centre in the plane frame
        s = (h - c[2]) / ray[2]
        p = c + s * ray
        return float(p[0]), float(p[1])


def fit_plane(dets: dict[int, np.ndarray], image_size: tuple[int, int], size: float = MARKER_M,
              ref: int | None = None, iters: int = 30) -> TablePlane:
    if len(dets) < 2:
        raise ValueError("need at least two markers")
    ids = sorted(dets)
    # the largest marker in the image (nearest the camera) gives the starting homography
    ref = ref if ref is not None else max(ids, key=lambda i: cv2.contourArea(dets[i].astype(np.float32)))
    sq = _square(size)
    H, _ = cv2.findHomography(dets[ref], sq, 0)
    img_pts = np.vstack([dets[i] for i in ids])
    poses: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for _ in range(iters):
        for i in ids:
            poses[i] = (np.eye(2), np.zeros(2)) if i == ref else _rigid(sq, _apply(H, dets[i]))
        model = np.vstack([(poses[i][0] @ sq.T).T + poses[i][1] for i in ids])
        H, _ = cv2.findHomography(img_pts, model, 0)
    err = np.linalg.norm(_apply(H, img_pts) - model, axis=1)
    markers = {i: {"center": [float(v) for v in poses[i][1]],
                   "angle_deg": float(np.degrees(np.arctan2(poses[i][0][1, 0], poses[i][0][0, 0]))),
                   "corners_px": dets[i].tolist()} for i in ids}
    plane = TablePlane(H, markers, image_size, float(np.sqrt((err ** 2).mean()) * 1000), ref)
    plane.camera = camera_from_homography(np.linalg.inv(H), image_size)
    return plane


def camera_from_homography(G: np.ndarray, image_size: tuple[int, int]) -> dict:
    """Focal length and pose from G = plane -> image (G ~ K [r1 r2 t]); principal point at the image centre."""
    w, h = image_size
    C = np.array([[1, 0, -w / 2], [0, 1, -h / 2], [0, 0, 1.0]])
    g = C @ G
    f2_a = -(g[0, 0] * g[0, 1] + g[1, 0] * g[1, 1]) / (g[2, 0] * g[2, 1])  # r1 . r2 = 0
    num = (g[0, 0] ** 2 + g[1, 0] ** 2) - (g[0, 1] ** 2 + g[1, 1] ** 2)  # |r1| = |r2|
    den = g[2, 1] ** 2 - g[2, 0] ** 2
    f2_b = num / den if abs(den) > 1e-12 else np.nan
    cands = [f for f in (f2_a, f2_b) if np.isfinite(f) and f > 0]
    if not cands:
        return {}
    f = float(np.sqrt(np.mean(cands)))
    K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1.0]])
    B = np.linalg.solve(K, G)
    lam = 2.0 / (np.linalg.norm(B[:, 0]) + np.linalg.norm(B[:, 1]))
    r1, r2, t = lam * B[:, 0], lam * B[:, 1], lam * B[:, 2]
    if t[2] < 0:  # the table must be in front of the camera
        r1, r2, t = -r1, -r2, -t
    R = np.column_stack([r1, r2, np.cross(r1, r2)])
    u, _, vt = np.linalg.svd(R)
    R = u @ vt
    centre = -R.T @ t
    view = R.T @ [0, 0, 1.0]  # optical axis in the plane frame
    return {"f_px": f, "f_candidates_px": [float(np.sqrt(c)) for c in cands], "K": K.tolist(), "R": R.tolist(),
            "t": t.tolist(), "centre_m": centre.tolist(), "height_m": float(abs(centre[2])),
            "tilt_below_horizon_deg": float(np.degrees(np.arcsin(abs(view[2]))))}
