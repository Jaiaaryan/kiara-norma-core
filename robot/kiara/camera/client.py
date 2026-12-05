"""Grab the newest frame of a camera (by role) from the elrobot-ik API as an OpenCV BGR image.

Camera ids change when a camera is plugged into another USB port. The configured ids (settings.CAMERAS) are
tried first; if one is no longer listed, the roles are re-resolved from what is attached: the world camera is
the one that sees the most table markers, the wrist camera the other one.
"""

from __future__ import annotations

import time

import cv2
import httpx
import numpy as np

from kiara.config.settings import CAMERAS, IK_URL


class CameraClient:
    def __init__(self, base_url: str = IK_URL, timeout: float = 10.0):
        self.http = httpx.Client(base_url=base_url, timeout=timeout)
        self.ids = dict(CAMERAS)

    def _decode(self, data: bytes) -> np.ndarray | None:
        return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)

    def resolve(self) -> dict[str, str]:
        """Re-assign roles from the attached cameras (needs exactly two)."""
        from kiara.markers.table_tags import detect  # local: keep camera import light

        listed = [c["id"] for c in self.http.get("/cameras").raise_for_status().json()]
        if all(i in listed for i in self.ids.values()):
            return self.ids
        if len(listed) != 2:
            raise RuntimeError(f"expected 2 cameras, found {len(listed)}: {listed}")
        seen = {}
        for cid in listed:
            img = self._decode(self.http.get(f"/cameras/{cid}/image").raise_for_status().content)
            seen[cid] = len(detect(img)) if img is not None else -1
        world = max(listed, key=seen.get)
        if seen[world] == min(seen.values()):
            raise RuntimeError(f"cannot tell world from wrist camera (markers seen: {seen}); set KIARA_WORLD_CAM")
        self.ids = {"world": world, "wrist": next(c for c in listed if c != world)}
        print(f"camera roles re-resolved: {self.ids} (markers seen: {seen})")
        return self.ids

    def jpeg(self, role: str) -> bytes:
        r = self.http.get(f"/cameras/{self.ids[role]}/image")
        if r.status_code == 404:
            self.resolve()
            r = self.http.get(f"/cameras/{self.ids[role]}/image")
        r.raise_for_status()
        return r.content

    def grab(self, role: str, settle_s: float = 0.0) -> np.ndarray:
        """Newest frame. settle_s waits first so the frame is taken after motion has stopped."""
        if settle_s:
            time.sleep(settle_s)
        img = self._decode(self.jpeg(role))
        if img is None:
            raise RuntimeError(f"could not decode a frame from camera {role}")
        return img
