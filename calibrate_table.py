"""Einmalige Tisch-Kalibrierung: Pixel -> Millimeter auf der Tischplatte.

Braucht ein Foto, auf dem das Schachbrett (9x6 innere Ecken, 25-mm-Felder)
ganz frei ist und möglichst alle vier Marker zu sehen sind: Roboter
zurückgezogen, nichts auf dem Schachbrett.

    python calibrate_table.py                  # Foto vom Handy
    python calibrate_table.py --source foto.png

Das Ergebnis table_calibration.json enthält die Lage der Marker-Ecken in
Tisch-Millimetern. Damit lässt sich danach jedes Bild umrechnen, in dem
mindestens zwei Marker zu sehen sind, egal aus welcher Kameraposition und in
welcher Auflösung. Das Schachbrett darf dann verdeckt sein.

Tisch-Koordinaten: Ursprung an einer inneren Ecke des Schachbretts, x entlang
der langen Seite, y entlang der kurzen, z nach oben. Das Kontrollbild
output/table_calibration.jpg zeigt Ursprung und Achsen.

Solange die Blätter nicht neu aufgeklebt werden, muss das nicht wiederholt
werden. Ein neuer Lauf kann den Ursprung an die gegenüberliegende Ecke legen;
alles, was auf den Tisch-Koordinaten aufbaut, ist danach neu zu kalibrieren.
"""

import argparse
import json
import math
import sys
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from camera import PHOTO_SOURCE, FrameSource
from detect_markers import OUTPUT_DIR, detect_markers, save_image

PATTERN = (9, 6)  # innere Ecken des Schachbretts
SQUARE_MM = 25.0
MARKER_MM = 80.0
DEFAULT_TABLE = Path(__file__).parent / "table_calibration.json"


class TableError(RuntimeError):
    pass


def to_mm(H: np.ndarray, points) -> np.ndarray:
    """Pixelpunkte (N x 2) über die Homographie H in Tisch-mm umrechnen."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 1, 2)
    return cv2.perspectiveTransform(pts, H).reshape(-1, 2)


def load_table(path: Path = DEFAULT_TABLE) -> dict:
    table = json.loads(Path(path).read_text(encoding="utf-8"))
    table["markers_mm"] = {int(k): np.array(v, dtype=np.float64)
                           for k, v in table["markers_mm"].items()}
    return table


def table_homography(image: np.ndarray, table: dict):
    """Homographie Pixel -> Tisch-mm für dieses Bild, bestimmt aus den darin
    sichtbaren Markern. Liefert (H, verwendete Marker-IDs)."""
    markers = detect_markers(image)
    ids = sorted(i for i in markers if i in table["markers_mm"])
    if len(ids) < 2:
        raise TableError(
            f"Nur {len(ids)} bekannte Marker im Bild (gefunden: {sorted(markers)}); "
            "für die Umrechnung in Millimeter sind mindestens zwei nötig.")
    px = np.concatenate([markers[i] for i in ids]).astype(np.float64)
    mm = np.concatenate([table["markers_mm"][i] for i in ids])
    H, _ = cv2.findHomography(px, mm)
    if H is None:
        raise TableError("Homographie aus den Markern nicht berechenbar.")
    return H, ids


def camera_nadir_mm(H: np.ndarray, image_shape, camera_height_mm: float) -> np.ndarray:
    """Punkt auf dem Tisch (mm) senkrecht unter der Kamera.

    Die Homographie legt die Lage der Kamera bis auf die Brennweite fest. Die
    Brennweite wird so gewählt, dass die Kamera in der gemessenen Höhe über dem
    Tisch steht. Annahmen: Bildmitte = optische Achse, keine Verzeichnung."""
    height, width = image_shape[:2]
    G = np.linalg.inv(H)  # Tisch-mm -> Pixel

    def camera_position(focal: float) -> np.ndarray:
        K_inv = np.array([[1 / focal, 0, -width / 2 / focal],
                          [0, 1 / focal, -height / 2 / focal], [0, 0, 1.0]])
        M = K_inv @ G
        scale = 1.0 / math.sqrt(np.linalg.norm(M[:, 0]) * np.linalg.norm(M[:, 1]))
        if M[2, 2] < 0:  # der Tisch liegt vor der Kamera
            scale = -scale
        r1, r2, t = M[:, 0] * scale, M[:, 1] * scale, M[:, 2] * scale
        U, _, Vt = np.linalg.svd(np.column_stack([r1, r2, np.cross(r1, r2)]))
        R = U @ Vt  # nächste echte Drehmatrix
        return -R.T @ t

    low, high = 200.0, 50000.0  # Brennweite in Pixeln; die Höhe wächst mit ihr
    for _ in range(60):
        mid = (low + high) / 2
        if abs(camera_position(mid)[2]) < camera_height_mm:
            low = mid
        else:
            high = mid
    return camera_position((low + high) / 2)[:2]


def point_at_height(H: np.ndarray, image_shape, pixel, height_mm: float,
                    camera_height_mm: float, marker_count: int = 4) -> np.ndarray:
    """Tisch-mm eines Bildpunkts, der height_mm über der Tischplatte liegt.

    Die Homographie gilt für die Tischebene; ein höher liegender Punkt
    erscheint von dem Punkt unter der Kamera weg nach außen verschoben. Das
    wird hier zurückgerechnet. Mit weniger als drei Markern ist die Schräglage
    der Kamera nicht verlässlich bestimmbar, dann zählt die Bildmitte."""
    plane = to_mm(H, [pixel])[0]
    if height_mm == 0:
        return plane
    if marker_count >= 3:
        nadir = camera_nadir_mm(H, image_shape, camera_height_mm)
    else:
        nadir = to_mm(H, [[image_shape[1] / 2.0, image_shape[0] / 2.0]])[0]
    return nadir + (plane - nadir) * (1.0 - height_mm / camera_height_mm)


def chessboard_mm(corners: np.ndarray) -> np.ndarray:
    """Tisch-mm für die 54 Ecken in der Reihenfolge von OpenCV."""
    cols, rows = PATTERN
    idx = np.arange(cols * rows)
    col, row = idx % cols, idx // cols
    ex = corners[1] - corners[0]
    ey = corners[cols] - corners[0]
    # Von oben gesehen soll x -> y gegen den Uhrzeigersinn drehen (z nach oben).
    # Im Bild zeigt y nach unten, dort ist das ein negatives Kreuzprodukt.
    if ex[0] * ey[1] - ex[1] * ey[0] > 0:
        row = rows - 1 - row
    return np.stack([col, row], axis=1) * SQUARE_MM


def draw_check(image, H, corners, markers) -> np.ndarray:
    out = image.copy()
    scale = max(1.0, image.shape[1] / 1600)
    thick = int(round(2 * scale))
    for x, y in corners:
        cv2.circle(out, (int(x), int(y)), int(4 * scale), (0, 200, 255), -1)
    H_inv = np.linalg.inv(H)
    origin, x_end, y_end = to_mm(H_inv, [[0, 0], [100, 0], [0, 100]]).astype(int)
    for end, color, name in ((x_end, (0, 0, 255), "x"), (y_end, (0, 180, 0), "y")):
        cv2.arrowedLine(out, tuple(origin), tuple(end), color, thick * 2, tipLength=0.12)
        cv2.putText(out, f"{name} (100 mm)", tuple(end + 10), cv2.FONT_HERSHEY_SIMPLEX,
                    0.8 * scale, color, thick, cv2.LINE_AA)
    cv2.circle(out, tuple(origin), int(9 * scale), (255, 0, 255), -1)
    for marker_id, pts in markers.items():
        cv2.polylines(out, [pts.astype(np.int32)], True, (0, 255, 0), thick)
        cx, cy = to_mm(H, [pts.mean(axis=0)])[0]
        px, py = pts.mean(axis=0).astype(int)
        text = f"ID {marker_id}: ({cx:.0f}, {cy:.0f}) mm"
        for color, t in (((0, 0, 0), thick * 3), ((0, 255, 255), thick)):
            cv2.putText(out, text, (px - int(120 * scale), py), cv2.FONT_HERSHEY_SIMPLEX,
                        0.7 * scale, color, t, cv2.LINE_AA)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--source", default=PHOTO_SOURCE,
                    help="Bilddatei, Bild-URL oder Kamera-Index (Standard: Handy-Einzelfoto)")
    ap.add_argument("--out", type=Path, default=DEFAULT_TABLE)
    args = ap.parse_args()

    try:
        src = FrameSource(args.source)
        image = src.read()
        src.close()
    except (RuntimeError, OSError, ValueError) as e:
        print(f"Abbruch: kein Bild von {args.source}: {e}")
        return 1
    height, width = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    found, corners = cv2.findChessboardCornersSB(
        gray, PATTERN, flags=cv2.CALIB_CB_EXHAUSTIVE | cv2.CALIB_CB_ACCURACY)
    markers = detect_markers(image)
    print(f"Bild {width}x{height}, Marker gefunden: {sorted(markers)}, "
          f"Schachbrett: {'ja' if found else 'nein'}")
    if not found:
        print("Abbruch: Schachbrett nicht vollständig sichtbar. Liegt etwas darauf "
              "oder verdeckt der Roboter einen Teil?")
        return 1
    if len(markers) < 2:
        print("Abbruch: mindestens zwei Marker müssen im Bild sein.")
        return 1
    corners = corners.reshape(-1, 2).astype(np.float64)
    board_mm = chessboard_mm(corners)

    H, _ = cv2.findHomography(corners, board_mm)
    fit = np.linalg.norm(to_mm(H, corners) - board_mm, axis=1)
    markers_mm = {i: to_mm(H, pts) for i, pts in markers.items()}

    print(f"\nSchachbrett-Anpassung: Abweichung im Mittel {fit.mean():.2f} mm, "
          f"maximal {fit.max():.2f} mm")
    print(f"Kantenlänge der Marker (gedruckt: {MARKER_MM:.0f} mm):")
    for i in sorted(markers_mm):
        p = markers_mm[i]
        sides = np.linalg.norm(p - np.roll(p, -1, axis=0), axis=1)
        cx, cy = p.mean(axis=0)
        print(f"  ID {i}: {sides.mean():5.1f} mm   Mitte bei ({cx:6.1f}, {cy:6.1f}) mm")

    # So wird später gerechnet: Homographie nur aus den Markern. Die Abweichung
    # an den Schachbrett-Ecken zeigt, wie genau das in der Tischmitte ist.
    H_markers, _ = cv2.findHomography(
        np.concatenate([markers[i] for i in sorted(markers)]).astype(np.float64),
        np.concatenate([markers_mm[i] for i in sorted(markers)]))
    check = np.linalg.norm(to_mm(H_markers, corners) - board_mm, axis=1)
    print(f"Umrechnung nur über die Marker, geprüft an den Schachbrett-Ecken: "
          f"im Mittel {check.mean():.2f} mm, maximal {check.max():.2f} mm")
    if len(markers) < 4:
        print(f"Hinweis: nur {len(markers)} Marker im Bild. Mit allen vier wird die "
              "Umrechnung am Rand genauer und verträgt verdeckte Marker.")

    OUTPUT_DIR.mkdir(exist_ok=True)
    check_path = OUTPUT_DIR / "table_calibration.jpg"
    save_image(check_path, draw_check(image, H, corners, markers))
    args.out.write_text(json.dumps({
        "created": datetime.now().isoformat(timespec="seconds"),
        "source": args.source,
        "image_size": [width, height],
        "square_mm": SQUARE_MM,
        "fit_mean_mm": round(float(fit.mean()), 3),
        "markers_mm": {str(i): markers_mm[i].round(3).tolist()
                       for i in sorted(markers_mm)},
    }, indent=2), encoding="utf-8")
    print(f"\nKontrollbild: {check_path}")
    print(f"Tisch-Kalibrierung gespeichert: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
