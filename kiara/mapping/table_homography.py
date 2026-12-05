"""Pixel <-> table mapping for the world camera, from calibration/world_table_homography.yaml.

Pixels are scaled when the live frame size differs from the size the homography was fitted at.
The file may carry `yaw_scale`: the homography then gives the point with true bearings around the arm's base, and
the bearing is scaled by it to get the coordinates the arm itself uses (see kiara.markers.grid.Grid.fit_arm).

Points above the table (z > 0: the top of an object, the pins of a board) need the camera's position, because the
homography alone puts them where their line of sight meets the table. The file carries it when the camera was
calibrated from the table (kiara.camcal.table_camera, `teach camera`):
- `camera_centre` [x, y, z]: the homography's table point is pulled towards the point below the camera by z / height.
- `camera_model` {K, dist, R, t}: a full lens model (only written when the lens comes from a multi-view calibration);
  pixels are then cast through it at every height, table level included.
Both are in the frame of the homography (true bearings, before yaw_scale).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import yaml

from kiara.camcal.table_camera import cast, project
from kiara.config.settings import CALIB_DIR

DEFAULT_PATH = CALIB_DIR / "world_table_homography.yaml"


def _warp(p: np.ndarray, k: float) -> np.ndarray:
    """Scale the bearing of point(s) (x, y) around the arm's base by k, keeping the distance."""
    if k == 1.0:
        return p
    r, th = np.hypot(p[..., 0], p[..., 1]), np.arctan2(p[..., 1], p[..., 0]) * k
    return np.stack([r * np.cos(th), r * np.sin(th)], axis=-1)


@dataclass
class TopView:
    """A picture of the plane at height z seen from straight above. Arm +X is up, +Y is left."""
    img: np.ndarray
    x_top: float  # arm x of the top edge, metres
    y_left: float  # arm y of the left edge
    px_per_mm: float
    z: float

    def to_px(self, x: float, y: float) -> tuple[float, float]:
        return (self.y_left - y) * 1000 * self.px_per_mm, (self.x_top - x) * 1000 * self.px_per_mm

    def to_table(self, u: float, v: float) -> tuple[float, float]:
        return self.x_top - v / self.px_per_mm / 1000, self.y_left - u / self.px_per_mm / 1000


class TableMapping:
    def __init__(self, H: np.ndarray, size: tuple[int, int], meta: dict | None = None):
        self.H = np.asarray(H, float)
        self.Hi = np.linalg.inv(self.H)
        self.size = (int(size[0]), int(size[1]))  # (width, height) the homography was fitted at
        self.meta = meta or {}
        self.yaw_scale = float(self.meta.get("yaw_scale") or 1.0)
        self.cam = self.meta.get("camera_model") or None
        self.centre = np.array(self.meta["camera_centre"], float) if self.meta.get("camera_centre") else None

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> "TableMapping | None":
        if not path.exists():
            return None
        d = yaml.safe_load(path.read_text())
        return cls(np.array(d["H_pixel_to_table"]), tuple(d["image_size"]), d)

    def _scale(self, frame_size: tuple[int, int] | None) -> tuple[float, float]:
        if frame_size is None:
            return 1.0, 1.0
        return self.size[0] / frame_size[0], self.size[1] / frame_size[1]

    @property
    def height_aware(self) -> bool:
        return bool(self.cam) or self.centre is not None

    def _check(self, z: float) -> None:
        if z and not self.height_aware:
            raise ValueError("the mapping holds at table level only: calibrate the camera from the table first "
                             "(Teach tab, or `python -m kiara.markers.teach camera`, then fit)")

    def pixels_to_table(self, px, frame_size: tuple[int, int] | None = None, z: float = 0.0) -> np.ndarray:
        """Pixels (N, 2) -> arm (x, y) of the points seen there at height z above the table."""
        self._check(z)
        px = np.asarray(px, float).reshape(-1, 2) * self._scale(frame_size)
        if self.cam:
            p = cast(px, self.cam["K"], self.cam["dist"], self.cam["R"], self.cam["t"], z)
        else:
            p = cv2.perspectiveTransform(px.reshape(-1, 1, 2), self.H).reshape(-1, 2)
            if z:
                p = self.centre[:2] + (p - self.centre[:2]) * (self.centre[2] - z) / self.centre[2]
        return _warp(p, self.yaw_scale)

    def table_to_pixels(self, xy, frame_size: tuple[int, int] | None = None, z: float = 0.0) -> np.ndarray:
        self._check(z)
        p = _warp(np.asarray(xy, float).reshape(-1, 2), 1 / self.yaw_scale)
        if self.cam:
            px = project(p, self.cam["K"], self.cam["dist"], self.cam["R"], self.cam["t"], z)
        else:
            if z:
                p = self.centre[:2] + (p - self.centre[:2]) * self.centre[2] / (self.centre[2] - z)
            px = cv2.perspectiveTransform(p.reshape(-1, 1, 2), self.Hi).reshape(-1, 2)
        return px / self._scale(frame_size)

    def pixel_to_table(self, u: float, v: float, frame_size: tuple[int, int] | None = None,
                       z: float = 0.0) -> tuple[float, float]:
        p = self.pixels_to_table([[u, v]], frame_size, z)[0]
        return float(p[0]), float(p[1])

    def table_to_pixel(self, x: float, y: float, frame_size: tuple[int, int] | None = None,
                       z: float = 0.0) -> tuple[float, float]:
        p = self.table_to_pixels([[x, y]], frame_size, z)[0]
        return float(p[0]), float(p[1])

    def top_view(self, img: np.ndarray, x: float, y: float, size_m: float = 0.06, z: float = 0.0,
                 px_per_mm: float = 8.0) -> TopView:
        """The square of side size_m around arm point (x, y) on the plane at height z, seen from straight above."""
        n = int(round(size_m * 1000 * px_per_mm))
        view = TopView(None, x + size_m / 2, y + size_m / 2, px_per_mm, z)
        c, r = np.meshgrid(np.arange(n) + 0.5, np.arange(n) + 0.5)
        xy = np.column_stack([view.x_top - r.ravel() / px_per_mm / 1000, view.y_left - c.ravel() / px_per_mm / 1000])
        m = self.table_to_pixels(xy, (img.shape[1], img.shape[0]), z).reshape(n, n, 2).astype(np.float32)
        view.img = cv2.remap(img, m[..., 0], m[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                             borderValue=(30, 30, 30))
        return view

    def draw_grid(self, img: np.ndarray, step: float = 0.05, x_range=(0.0, 0.30), y_range=(-0.20, 0.20)) -> np.ndarray:
        """Table grid every `step` m plus the arm's +X (red) / +Y (green) axes, drawn onto a copy of img."""
        out = img.copy()
        fs = (img.shape[1], img.shape[0])
        to_px = lambda x, y: tuple(int(round(c)) for c in self.table_to_pixel(x, y, fs))  # noqa: E731
        xs, ys = np.arange(x_range[0], x_range[1] + 1e-9, step), np.arange(y_range[0], y_range[1] + 1e-9, step)
        k = max(1, round(img.shape[1] / 960))
        for x in xs:  # drawn cell by cell: with a yaw scale the lines are slightly curved in the image
            cv2.polylines(out, [np.array([to_px(x, y) for y in ys], np.int32)], False, (255, 200, 0), k)
        for y in ys:
            cv2.polylines(out, [np.array([to_px(x, y) for x in xs], np.int32)], False, (255, 200, 0), k)
        cv2.arrowedLine(out, to_px(0, 0), to_px(0.1, 0), (0, 0, 255), 2)
        cv2.arrowedLine(out, to_px(0, 0), to_px(0, 0.1), (0, 255, 0), 2)
        return out
