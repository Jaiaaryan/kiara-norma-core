"""Bildquelle für die Skripte: Kamera-Index, Bilddatei oder HTTP-URL.

    FrameSource("0")                      # Kamera 0 an diesem PC
    FrameSource("bild.jpeg")              # Standbild
    FrameSource("http://host:8020/api/v1/cameras/<id>/image")   # JPEG per HTTP
"""

import sys
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from detect_markers import load_image

# Handy mit der App "IP Webcam" im lokalen Netz; /shot.jpg ist das aktuelle Bild.
# Ändert sich die IP des Handys, hier anpassen oder --source angeben.
DEFAULT_SOURCE = "http://192.168.1.192:8080/shot.jpg"
# Einzelfoto in voller Auflösung mit Autofokus (ca. 3 s). Andere Bildgröße als
# das Livebild, Pixelkoordinaten sind also nicht übertragbar.
PHOTO_SOURCE = "http://192.168.1.192:8080/photoaf.jpg"
# Höhe der Kameralinse über der Tischplatte, mit dem Lineal gemessen. Wird das
# Handy versetzt, neu messen.
CAMERA_HEIGHT_MM = 595.0


class FrameSource:
    def __init__(self, source: str, width: int = 1280, height: int = 720):
        self.source = source
        self._cap = None
        self._still = None
        self._is_url = source.startswith(("http://", "https://"))

        if source.isdigit():
            # DirectShow öffnet unter Windows deutlich schneller als der Standard
            backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
            self._cap = cv2.VideoCapture(int(source), backend)
            if not self._cap.isOpened():
                raise RuntimeError(f"Kamera {source} konnte nicht geöffnet werden")
            self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            for _ in range(10):  # Belichtung einschwingen lassen
                self._cap.read()
        elif not self._is_url:
            self._still = load_image(Path(source))

    def read(self) -> np.ndarray:
        if self._cap is not None:
            ok, frame = self._cap.read()
            if not ok:
                raise RuntimeError(f"Kamera {self.source} liefert kein Bild")
            return frame
        if self._is_url:
            # großzügig, weil ein Foto mit Autofokus mehrere Sekunden dauern kann
            with urllib.request.urlopen(self.source, timeout=15) as resp:
                data = np.frombuffer(resp.read(), dtype=np.uint8)
            frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
            if frame is None:
                raise RuntimeError(f"Kein Bild von {self.source}")
            return frame
        return self._still.copy()

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
