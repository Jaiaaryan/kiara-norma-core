"""Erkennt ArUco-Marker (DICT_4X4_50) in Bildern.

Aufruf:
    python detect_markers.py                 # alle Bilder im Skriptordner
    python detect_markers.py bild1.jpeg ...  # bestimmte Bilder

Gibt pro Marker ID, Mittelpunkt und die vier Eckpunkte (Pixel) aus und
speichert ein beschriftetes Bild nach output/<name>_markers.jpg.
"""

import sys
from pathlib import Path

import cv2
import numpy as np

ARUCO_DICT = cv2.aruco.DICT_4X4_50
EXPECTED_IDS = (0, 1, 2, 3)
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp"}
OUTPUT_DIR = Path(__file__).parent / "output"


def load_image(path: Path) -> np.ndarray:
    # imdecode statt imread, damit auch Pfade mit Umlauten unter Windows gehen
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Bild konnte nicht gelesen werden: {path}")
    return img


def save_image(path: Path, img: np.ndarray) -> None:
    ok, buf = cv2.imencode(path.suffix, img)
    if not ok:
        raise ValueError(f"Bild konnte nicht kodiert werden: {path}")
    buf.tofile(str(path))


def detect_markers(img: np.ndarray) -> dict[int, np.ndarray]:
    """Liefert {marker_id: 4x2-Array der Ecken}.

    Eckenreihenfolge wie von OpenCV: oben links, oben rechts, unten rechts,
    unten links, bezogen auf die Marker-Orientierung, nicht auf das Bild.
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    detector = cv2.aruco.ArucoDetector(
        cv2.aruco.getPredefinedDictionary(ARUCO_DICT), params
    )
    corners, ids, _rejected = detector.detectMarkers(gray)
    if ids is None:
        return {}
    return {int(i): c.reshape(4, 2) for i, c in zip(ids.flatten(), corners)}


def draw_markers(img: np.ndarray, markers: dict[int, np.ndarray]) -> np.ndarray:
    out = img.copy()
    for marker_id, pts in markers.items():
        cv2.polylines(out, [pts.astype(np.int32)], True, (0, 255, 0), 2)
        # Ecke 0 (oben links am Marker) markieren, damit die Orientierung sichtbar ist
        cv2.circle(out, tuple(pts[0].astype(int)), 5, (0, 0, 255), -1)
        cx, cy = pts.mean(axis=0).astype(int)
        cv2.circle(out, (cx, cy), 4, (255, 0, 0), -1)
        cv2.putText(out, f"ID {marker_id}", (cx + 8, cy - 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.putText(out, f"ID {marker_id}", (cx + 8, cy - 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2, cv2.LINE_AA)
    return out


def process(path: Path) -> bool:
    img = load_image(path)
    markers = detect_markers(img)

    print(f"\n{path.name}  ({img.shape[1]}x{img.shape[0]})")
    for marker_id in sorted(markers):
        pts = markers[marker_id]
        cx, cy = pts.mean(axis=0)
        ecken = "  ".join(f"({x:7.1f},{y:6.1f})" for x, y in pts)
        print(f"  ID {marker_id}: Mitte ({cx:7.1f},{cy:6.1f})  Ecken {ecken}")

    missing = sorted(set(EXPECTED_IDS) - set(markers))
    if missing:
        print(f"  FEHLT: Marker {missing} nicht gefunden")

    OUTPUT_DIR.mkdir(exist_ok=True)
    out_path = OUTPUT_DIR / f"{path.stem}_markers.jpg"
    save_image(out_path, draw_markers(img, markers))
    print(f"  -> {out_path}")
    return not missing


def main() -> int:
    if len(sys.argv) > 1:
        paths = [Path(p) for p in sys.argv[1:]]
    else:
        folder = Path(__file__).parent
        paths = sorted(p for p in folder.iterdir()
                       if p.suffix.lower() in IMAGE_SUFFIXES)
    if not paths:
        print("Keine Bilder gefunden.")
        return 1
    results = [process(p) for p in paths]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
