"""A metric 2-D grid on the table, defined by the printed ArUco markers alone, and its link to the arm frame.

Grid frame: origin at the centre of the lowest-id marker, +X towards the next-lowest-id marker, Z up, metres.
The marker layout in that frame is measured once (Grid.from_plane) and stored in calibration/table_grid.yaml. From
then on any world frame that shows at least one marker gives pixel -> grid (pixel_to_grid), so the grid survives a
moved camera as long as the markers stay put.

The link grid -> arm is taught: the tool tip is put on points with known grid coordinates (the marker centres) and
the arm's own x, y is recorded for each. fit_arm() finds the rotation and offset between the two frames.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import yaml

from kiara.config.settings import CALIB_DIR
from kiara.markers.table_tags import MARKER_M, TablePlane, _apply, _rigid, _square, detect

GRID_FILE = CALIB_DIR / "table_grid.yaml"
YAW_MIN_SAMPLES = 6
YAW_SCALES = np.round(np.arange(0.90, 1.3001, 0.002), 3)  # base yaw scales tried by fit_arm
# chessboard inner corners offered as touch targets (0-based column and row of the 9x6 pattern)
BOARD_COLS, BOARD_ROWS = (0, 2, 4, 6, 8), (0, 3, 5)


def yaw_warp(p, k: float) -> np.ndarray:
    """Scale the bearing of point(s) p (x, y around the arm's base axis) by k, keeping the distance. Shape is kept."""
    p = np.asarray(p, float)
    if k == 1.0:
        return p
    r, th = np.hypot(p[..., 0], p[..., 1]), np.arctan2(p[..., 1], p[..., 0]) * k
    return np.stack([r * np.cos(th), r * np.sin(th)], axis=-1)


def _rot(deg: float) -> np.ndarray:
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[c, -s], [s, c]])


@dataclass
class Grid:
    markers: dict[int, dict]  # id -> {"center": [x, y], "angle_deg": a} in the grid frame
    size: float = MARKER_M
    samples: list[dict] = field(default_factory=list)  # taught pairs: {"label", "grid": [x, y], "arm": [x, y], "z"}
    registration: dict = field(default_factory=dict)  # {"R", "t", "n_samples", "residual_mm", "scale"}
    points: dict[str, dict] = field(default_factory=dict)  # name -> {"grid": [x, y], "arm": [x, y]}
    roi: list[float] | None = None  # work area [xmin, ymin, xmax, ymax] in the grid frame; None = the marker rectangle
    skipped: list[str] = field(default_factory=list)  # touch targets the arm cannot reach
    board: dict | None = None  # chessboard lying on the table: {"pattern": [cols, rows], "corners": [[x, y], ...]}

    @classmethod
    def from_plane(cls, plane: TablePlane, size: float = MARKER_M) -> "Grid":
        ids = sorted(plane.markers)
        origin = np.array(plane.markers[ids[0]]["center"])
        turn = plane.markers[ids[0]]["angle_deg"]
        if len(ids) > 1:
            d = np.array(plane.markers[ids[1]]["center"]) - origin
            turn = float(np.degrees(np.arctan2(d[1], d[0])))
        back = _rot(-turn)
        return cls({i: {"center": [float(v) for v in back @ (np.array(m["center"]) - origin)],
                        "angle_deg": float((m["angle_deg"] - turn + 180) % 360 - 180)}
                    for i, m in plane.markers.items()}, size)

    def corners(self, i: int) -> np.ndarray:
        m = self.markers[i]
        return (_rot(m["angle_deg"]) @ _square(self.size).T).T + m["center"]

    def targets(self) -> list[dict]:
        """Points on the table that can be touched. With a chessboard on the table: a spread of its inner corners
        first (id 'b<col><row>'). Then every marker's centre cross ('m<marker>') and the 4 corners of its black
        square ('m<marker>c<1-4>'). `group` says which belong together in a list."""
        out = []
        if self.board:
            cols, rows = self.board["pattern"]
            for r in BOARD_ROWS:
                out += [{"id": f"b{c}{r}", "label": f"board c{c + 1} r{r + 1}", "group": f"board row {r + 1}",
                         "grid": [float(v) for v in self.board["corners"][r * cols + c]]}
                        for c in BOARD_COLS if c < cols and r < rows]
        out += [{"id": f"m{i}", "label": f"marker {i} centre", "group": "marker centres",
                 "grid": [float(v) for v in self.markers[i]["center"]]} for i in sorted(self.markers)]
        for i in sorted(self.markers):
            out += [{"id": f"m{i}c{k + 1}", "label": f"marker {i} corner {k + 1}", "group": f"marker {i} corners",
                     "grid": [float(v) for v in c]} for k, c in enumerate(self.corners(i))]
        return out

    def roi_box(self, margin: float = 0.01) -> list[float]:
        """The work area: the stored roi, else the rectangle around the markers' outer edges plus a margin."""
        if self.roi:
            return list(self.roi)
        c = np.vstack([self.corners(i) for i in self.markers])
        return [*(c.min(0) - margin).tolist(), *(c.max(0) + margin).tolist()]

    def pixel_to_grid(self, dets: dict[int, np.ndarray]) -> np.ndarray:
        """Homography image pixel -> grid metres from the markers seen in this frame."""
        ids = [i for i in sorted(dets) if i in self.markers]
        if not ids:
            raise ValueError(f"none of the grid's markers {sorted(self.markers)} is in view")
        H, _ = cv2.findHomography(np.vstack([dets[i] for i in ids]), np.vstack([self.corners(i) for i in ids]), 0)
        return H

    def fit_arm(self) -> dict:
        """Grid -> arm from the taught samples.

        Fewer than 6 samples: a rotation and offset, x_arm = R x_grid + t.
        From 6 on, also the base's yaw scale k: x_arm = yaw_warp(R x_grid + t, k). The IK service spreads the base
        servo's calibrated arc over the model's joint range, so when the base cannot turn as far as the model says,
        every bearing around the base reads k times too large (k = 1.08 found on this arm, 2026-12-05). k is searched;
        for each k the rotation and offset are fitted to the samples with their bearings scaled back.
        Residuals mean something from 3 samples on.
        """
        if len(self.samples) < 2:
            raise ValueError("need at least two taught points")
        g = np.array([s["grid"] for s in self.samples], float)
        a = np.array([s["arm"] for s in self.samples], float)
        best = None
        for k in (YAW_SCALES if len(g) >= YAW_MIN_SAMPLES else (1.0,)):
            R, t = _rigid(g, yaw_warp(a, 1 / k))
            res = np.linalg.norm(yaw_warp((R @ g.T).T + t, k) - a, axis=1) * 1000
            if best is None or (res ** 2).sum() < (best[3] ** 2).sum():
                best = (float(k), R, t, res)
        k, R, t, res = best
        scale = float(np.sqrt(((a - a.mean(0)) ** 2).sum() / ((g - g.mean(0)) ** 2).sum()))  # 1.0 = arm agrees on size
        self.registration = {"model": "yaw" if len(g) >= YAW_MIN_SAMPLES else "rigid", "R": R.tolist(),
                             "t": t.tolist(), "yaw_scale": k, "n_samples": len(g),
                             "residual_mm": [float(r) for r in res], "scale": scale}
        return self.registration

    def to_arm(self, x: float, y: float) -> tuple[float, float]:
        reg = self.registration
        p = yaw_warp(np.array(reg["R"]) @ [x, y] + reg["t"], reg.get("yaw_scale", 1.0))
        return float(p[0]), float(p[1])

    def to_grid(self, x: float, y: float) -> tuple[float, float]:
        reg = self.registration
        p = np.linalg.solve(np.array(reg["R"]), yaw_warp(np.array([x, y]), 1 / reg.get("yaw_scale", 1.0)) - reg["t"])
        return float(p[0]), float(p[1])

    def pixel_to_arm(self, dets: dict[int, np.ndarray] | None, H: np.ndarray | None = None) -> np.ndarray:
        """Homography pixel -> arm table point, through the markers in `dets` or a stored pixel -> grid H.
        With a yaw scale in the registration the result still needs yaw_warp(point, yaw_scale) applied."""
        A = np.eye(3)
        A[:2, :2], A[:2, 2] = self.registration["R"], self.registration["t"]
        return A @ (self.pixel_to_grid(dets) if H is None else H)

    @classmethod
    def load(cls, path: Path = GRID_FILE) -> "Grid | None":
        if not path.exists():
            return None
        d = yaml.safe_load(path.read_text())
        return cls({int(i): m for i, m in d["markers"].items()}, d.get("marker_size_m", MARKER_M),
                   d.get("samples") or [], d.get("registration") or {}, d.get("points") or {}, d.get("roi"),
                   d.get("skipped") or [], d.get("board"))

    def save(self, path: Path = GRID_FILE) -> None:
        path.parent.mkdir(exist_ok=True)
        ids = sorted(self.markers)
        path.write_text(yaml.safe_dump({
            "description": f"Table grid from ArUco DICT_4X4_50 markers; origin = marker {ids[0]} centre, +X towards "
                           f"marker {ids[min(1, len(ids) - 1)]}, metres. samples = tool tip touched on grid points; "
                           "registration = grid -> arm (x_arm = R x_grid + t)",
            "marker_size_m": self.size, "markers": self.markers, "samples": self.samples,
            "registration": self.registration, "points": self.points, "roi": self.roi,
            "skipped": self.skipped, "board": self.board}, sort_keys=False))


@dataclass
class WorldView:
    """One world frame seen through the grid: pixel -> grid for this frame and the work area in pixels."""
    H: np.ndarray  # pixel -> grid metres
    poly: np.ndarray  # 4x2 work-area corners in pixels
    box: tuple[int, int, int, int]  # x0, y0, x1, y1 of the crop that contains the work area
    markers: list[int]  # grid markers seen in this frame

    def inside(self, u: float, v: float) -> bool:
        return cv2.pointPolygonTest(self.poly.astype(np.float32), (float(u), float(v)), False) >= 0

    def to_grid(self, u: float, v: float) -> tuple[float, float]:
        x, y = _apply(self.H, [[u, v]])[0]
        return float(x), float(y)

    def rectify(self, img: np.ndarray, width: int = 960) -> tuple[np.ndarray, np.ndarray]:
        """The work area seen from straight above, filling a picture `width` pixels wide: (picture, M), where M maps
        a full-frame pixel to a pixel of that picture. The side of the work area that is at the top of the camera
        image stays at the top. Only the table surface is right in it: anything standing up looks stretched."""
        poly = self.poly.astype(np.float32)
        if cv2.contourArea(poly, oriented=True) < 0:  # make the corners run clockwise as seen in the image
            poly = poly[::-1]
        poly = np.roll(poly, -int(np.argmin(poly.sum(axis=1))), axis=0)  # start at the top-left one
        g = _apply(self.H, poly)
        across, down = np.linalg.norm(g[1] - g[0]), np.linalg.norm(g[3] - g[0])  # metres
        height = max(1, round(width * down / across))
        M = cv2.getPerspectiveTransform(poly, np.float32([[0, 0], [width, 0], [width, height], [0, height]]))
        return cv2.warpPerspective(img, M, (width, height), flags=cv2.INTER_LINEAR), M

    def crop(self, img: np.ndarray) -> np.ndarray:
        """The work area only: everything outside it blacked out, cut to its bounding box."""
        mask = np.zeros(img.shape[:2], np.uint8)
        cv2.fillConvexPoly(mask, np.round(self.poly).astype(np.int32), 255)
        x0, y0, x1, y1 = self.box
        return cv2.bitwise_and(img, img, mask=mask)[y0:y1, x0:x1]


def world_view(img: np.ndarray, grid: Grid | None = None, dets: dict[int, np.ndarray] | None = None,
               pad_px: int = 4) -> WorldView | None:
    """None when there is no grid file or none of its markers is in the frame."""
    grid = grid or Grid.load()
    if grid is None:
        return None
    dets = detect(img) if dets is None else dets
    seen = [i for i in sorted(dets) if i in grid.markers]
    if not seen:
        return None
    H = grid.pixel_to_grid(dets)
    x0, y0, x1, y1 = grid.roi_box()
    poly = _apply(np.linalg.inv(H), [[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
    h, w = img.shape[:2]
    lo = np.clip(np.floor(poly.min(0)) - pad_px, 0, [w - 1, h - 1]).astype(int)
    hi = np.clip(np.ceil(poly.max(0)) + pad_px, 1, [w, h]).astype(int)
    return WorldView(H, poly, (int(lo[0]), int(lo[1]), int(hi[0]), int(hi[1])), seen)


def draw_targets(img: np.ndarray, grid: Grid, view: WorldView, current: str | None = None) -> np.ndarray:
    """Touch targets on the world image: green = touched, grey = skipped, yellow = still to do; the current one
    gets a large red cross-hair and its label."""
    out = img.copy()
    Hi = np.linalg.inv(view.H)
    k = max(1, round(img.shape[1] / 640))
    done = {s.get("target") for s in grid.samples}
    for t in grid.targets():
        u, v = (int(round(c)) for c in _apply(Hi, [t["grid"]])[0])
        color = (0, 200, 0) if t["id"] in done else (150, 150, 150) if t["id"] in grid.skipped else (0, 220, 255)
        cv2.circle(out, (u, v), 3 * k, color, -1)
        cv2.circle(out, (u, v), 3 * k, (0, 0, 0), 1)
        if t["id"] == current:
            cv2.circle(out, (u, v), 8 * k, (0, 0, 255), k)
            cv2.drawMarker(out, (u, v), (0, 0, 255), cv2.MARKER_CROSS, 26 * k, k)
            cv2.putText(out, t["label"], (u + 10 * k, v - 10 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.35 * k, (255, 255, 255), 3 * k)
            cv2.putText(out, t["label"], (u + 10 * k, v - 10 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.35 * k, (0, 0, 255), k)
    return out


def draw(img: np.ndarray, grid: Grid, dets: dict[int, np.ndarray] | None, step: float = 0.05, pad: float = 0.05,
         H: np.ndarray | None = None) -> np.ndarray:
    """Grid lines every `step` m around the markers, the grid axes, marker ids, taught samples and named points.
    The pixel -> grid homography comes from the markers in `dets`, or is given as H (a stored one)."""
    out = img.copy()
    Hi = np.linalg.inv(grid.pixel_to_grid(dets) if H is None else H)
    k = max(1, round(img.shape[1] / 640))  # line width and text size follow the frame size

    def px(x, y):
        u, v = _apply(Hi, [[x, y]])[0]
        return int(round(u)), int(round(v))

    c = np.array([m["center"] for m in grid.markers.values()])
    lo = np.floor((c.min(0) - grid.size / 2 - pad) / step) * step
    hi = np.ceil((c.max(0) + grid.size / 2 + pad) / step) * step
    for x in np.arange(lo[0], hi[0] + 1e-9, step):
        cv2.line(out, px(x, lo[1]), px(x, hi[1]), (255, 200, 0), k)
        cv2.putText(out, f"{x * 100:.0f}", px(x, lo[1]), cv2.FONT_HERSHEY_SIMPLEX, 0.3 * k, (255, 200, 0), k)
    for y in np.arange(lo[1], hi[1] + 1e-9, step):
        cv2.line(out, px(lo[0], y), px(hi[0], y), (255, 200, 0), k)
        cv2.putText(out, f"{y * 100:.0f}", px(lo[0], y), cv2.FONT_HERSHEY_SIMPLEX, 0.3 * k, (255, 200, 0), k)
    cv2.arrowedLine(out, px(0, 0), px(0.1, 0), (0, 0, 255), 2 * k)
    cv2.arrowedLine(out, px(0, 0), px(0, 0.1), (0, 255, 0), 2 * k)
    for i, m in grid.markers.items():
        cv2.putText(out, f"id {i}", px(*m["center"]), cv2.FONT_HERSHEY_SIMPLEX, 0.4 * k, (0, 0, 255), k)
    for s in grid.samples:
        cv2.circle(out, px(*s["grid"]), 4 * k, (0, 255, 255), k)
    for name, p in grid.points.items():
        cv2.drawMarker(out, px(*p["grid"]), (255, 0, 255), cv2.MARKER_CROSS, 8 * k, k)
        cv2.putText(out, name, px(*p["grid"]), cv2.FONT_HERSHEY_SIMPLEX, 0.4 * k, (255, 0, 255), k)
    return out
