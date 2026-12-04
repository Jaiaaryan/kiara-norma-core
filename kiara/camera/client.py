"""Grab the newest frame of a camera (by role) from the elrobot-ik API as an OpenCV BGR image."""

from __future__ import annotations

import time

import cv2
import httpx
import numpy as np

from kiara.config.settings import CAMERAS, IK_URL


class CameraClient:
    def __init__(self, base_url: str = IK_URL, timeout: float = 10.0):
        self.http = httpx.Client(base_url=base_url, timeout=timeout)

    def jpeg(self, role: str) -> bytes:
        r = self.http.get(f"/cameras/{CAMERAS[role]}/image")
        r.raise_for_status()
        return r.content

    def grab(self, role: str, settle_s: float = 0.0) -> np.ndarray:
        """Newest frame. settle_s waits first so the frame is taken after motion has stopped."""
        if settle_s:
            time.sleep(settle_s)
        img = cv2.imdecode(np.frombuffer(self.jpeg(role), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError(f"could not decode a frame from camera {role}")
        return img
