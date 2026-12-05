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
from kiara.markers.table_tags import MARKER_M, TablePlane, _apply, _rigid, _square

GRID_FILE = CALIB_DIR / "table_grid.yaml"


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

    def pixel_to_grid(self, dets: dict[int, np.ndarray]) -> np.ndarray:
        """Homography image pixel -> grid metres from the markers seen in this frame."""
        ids = [i for i in sorted(dets) if i in self.markers]
        if not ids:
            raise ValueError(f"none of the grid's markers {sorted(self.markers)} is in view")
        H, _ = cv2.findHomography(np.vstack([dets[i] for i in ids]), np.vstack([self.corners(i) for i in ids]), 0)
        return H

    def fit_arm(self) -> dict:
        """Rotation and offset grid -> arm from the taught samples. Residuals mean something from 3 samples on."""
        if len(self.samples) < 2:
            raise ValueError("need at least two taught points")
        g = np.array([s["grid"] for s in self.samples], float)
        a = np.array([s["arm"] for s in self.samples], float)
        R, t = _rigid(g, a)
        res = np.linalg.norm((R @ g.T).T + t - a, axis=1) * 1000
        scale = float(np.sqrt(((a - a.mean(0)) ** 2).sum() / ((g - g.mean(0)) ** 2).sum()))  # 1.0 = arm agrees on size
        self.registration = {"R": R.tolist(), "t": t.tolist(), "n_samples": len(g),
                             "residual_mm": [float(r) for r in res], "scale": scale}
        return self.registration

    def to_arm(self, x: float, y: float) -> tuple[float, float]:
        p = np.array(self.registration["R"]) @ [x, y] + self.registration["t"]
        return float(p[0]), float(p[1])

    def to_grid(self, x: float, y: float) -> tuple[float, float]:
        p = np.array(self.registration["R"]).T @ (np.array([x, y]) - self.registration["t"])
        return float(p[0]), float(p[1])

    def pixel_to_arm(self, dets: dict[int, np.ndarray]) -> np.ndarray:
        A = np.eye(3)
        A[:2, :2], A[:2, 2] = self.registration["R"], self.registration["t"]
        return A @ self.pixel_to_grid(dets)

    @classmethod
    def load(cls, path: Path = GRID_FILE) -> "Grid | None":
        if not path.exists():
            return None
        d = yaml.safe_load(path.read_text())
        return cls({int(i): m for i, m in d["markers"].items()}, d.get("marker_size_m", MARKER_M),
                   d.get("samples") or [], d.get("registration") or {}, d.get("points") or {})

    def save(self, path: Path = GRID_FILE) -> None:
        path.parent.mkdir(exist_ok=True)
        ids = sorted(self.markers)
        path.write_text(yaml.safe_dump({
            "description": f"Table grid from ArUco DICT_4X4_50 markers; origin = marker {ids[0]} centre, +X towards "
                           f"marker {ids[min(1, len(ids) - 1)]}, metres. samples = tool tip touched on grid points; "
                           "registration = grid -> arm (x_arm = R x_grid + t)",
            "marker_size_m": self.size, "markers": self.markers, "samples": self.samples,
            "registration": self.registration, "points": self.points}, sort_keys=False))


def draw(img: np.ndarray, grid: Grid, dets: dict[int, np.ndarray], step: float = 0.05, pad: float = 0.05) -> np.ndarray:
    """Grid lines every `step` m around the markers, the grid axes, marker ids, taught samples and named points."""
    out = img.copy()
    Hi = np.linalg.inv(grid.pixel_to_grid(dets))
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
