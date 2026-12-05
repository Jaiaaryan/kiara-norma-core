"""Grab the newest frame of a camera (by role) from the elrobot-ik API as an OpenCV BGR image.

Camera ids change when a camera is plugged into another USB port. The configured ids (settings.CAMERAS) are
tried first; if one is no longer listed, the roles are re-resolved from what is attached: the world camera is
the one that sees the most table markers, the wrist camera the other one.

With settings.WORLD_URL set, the world camera is a network stream instead (a phone running "IP Webcam", as in
Bernd Klein's rig, branch beklein/pcb-bench-twin): frames come from its MJPEG stream, or from the JPEG snapshot
URL when the stream gives nothing. FrameStream is ported from his sim/benchsim/topcam.py.
"""

from __future__ import annotations

import threading
import time

import cv2
import httpx
import numpy as np

from kiara.config.settings import CAMERAS, IK_URL, WORLD_URL, WORLD_VIDEO_URL

STREAM_RETRY_S = 30.0  # after the stream gave nothing, snapshots are used for this long before it is tried again


class FrameStream:
    """MJPEG reader (IP Webcam: /video about 20 fps, /shot.jpg about 2). Runs only while someone asks for frames:
    it stops itself after `idle_s` without a request."""

    def __init__(self, url: str, idle_s: float = 5.0):
        self.url, self.idle_s = url, idle_s
        self.frame: np.ndarray | None = None
        self.t = 0.0
        self.asked = 0.0
        self.failed = -1e9
        self.thread: threading.Thread | None = None

    def latest(self, max_age: float = 0.3, wait: float = 3.0) -> np.ndarray | None:
        """A frame newer than max_age, or None when the stream gives none within `wait` seconds."""
        if time.time() - self.failed < STREAM_RETRY_S:
            return None
        self.asked = time.time()
        if not (self.thread and self.thread.is_alive()):
            self.thread = threading.Thread(target=self._run, daemon=True, name="world-stream")
            self.thread.start()
        t0 = time.time()
        while time.time() - t0 < wait:
            if self.frame is not None and time.time() - self.t < max_age:
                return self.frame
            time.sleep(0.02)
        self.failed = time.time()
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


_streams: dict[str, FrameStream] = {}  # one reader per URL, shared by every CameraClient in this process


class CameraClient:
    def __init__(self, base_url: str = IK_URL, timeout: float = 10.0, world_url: str = WORLD_URL,
                 world_video_url: str = WORLD_VIDEO_URL):
        self.http = httpx.Client(base_url=base_url, timeout=timeout)
        self.ids = dict(CAMERAS)
        self.world_url = world_url
        self.stream = _streams.setdefault(world_video_url, FrameStream(world_video_url)) if world_video_url else None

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
        if role == "world" and self.world_url:
            return httpx.get(self.world_url, timeout=5.0).raise_for_status().content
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
        if role == "world" and self.stream:
            img = self.stream.latest()
            if img is not None:
                return img.copy()
        img = self._decode(self.jpeg(role))
        if img is None:
            raise RuntimeError(f"could not decode a frame from camera {role}")
        return img
