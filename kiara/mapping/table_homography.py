"""Pixel <-> table-plane mapping for the world camera, from calibration/world_table_homography.yaml.

Pixels are scaled when the live frame size differs from the size the homography was fitted at.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import yaml

from kiara.config.settings import CALIB_DIR

DEFAULT_PATH = CALIB_DIR / "world_table_homography.yaml"


class TableMapping:
    def __init__(self, H: np.ndarray, size: tuple[int, int], meta: dict | None = None):
        self.H = np.asarray(H, float)
        self.Hi = np.linalg.inv(self.H)
        self.size = (int(size[0]), int(size[1]))  # (width, height) the homography was fitted at
        self.meta = meta or {}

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

    def pixel_to_table(self, u: float, v: float, frame_size: tuple[int, int] | None = None) -> tuple[float, float]:
        sx, sy = self._scale(frame_size)
        p = cv2.perspectiveTransform(np.array([[[u * sx, v * sy]]], float), self.H)[0, 0]
        return float(p[0]), float(p[1])

    def table_to_pixel(self, x: float, y: float, frame_size: tuple[int, int] | None = None) -> tuple[float, float]:
        sx, sy = self._scale(frame_size)
        p = cv2.perspectiveTransform(np.array([[[x, y]]], float), self.Hi)[0, 0]
        return float(p[0] / sx), float(p[1] / sy)

    def draw_grid(self, img: np.ndarray, step: float = 0.05, x_range=(0.0, 0.30), y_range=(-0.20, 0.20)) -> np.ndarray:
        """Table grid every `step` m plus the arm's +X (red) / +Y (green) axes, drawn onto a copy of img."""
        out = img.copy()
        fs = (img.shape[1], img.shape[0])
        to_px = lambda x, y: tuple(int(round(c)) for c in self.table_to_pixel(x, y, fs))  # noqa: E731
        for x in np.arange(x_range[0], x_range[1] + 1e-9, step):
            cv2.line(out, to_px(x, y_range[0]), to_px(x, y_range[1]), (255, 200, 0), 1)
        for y in np.arange(y_range[0], y_range[1] + 1e-9, step):
            cv2.line(out, to_px(x_range[0], y), to_px(x_range[1], y), (255, 200, 0), 1)
        cv2.arrowedLine(out, to_px(0, 0), to_px(0.1, 0), (0, 0, 255), 2)
        cv2.arrowedLine(out, to_px(0, 0), to_px(0, 0.1), (0, 255, 0), 2)
        return out
