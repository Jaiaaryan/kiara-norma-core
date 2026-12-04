"""Generate print-ready calibration targets as vector PDFs (exact millimetres).

    uv run python -m kiara.printables.generate           # writes print/chessboard.pdf and print/aruco_markers.pdf

Print at 100% / "Actual size" (never "Fit to page") and check the 100 mm scale bar with a ruler.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parents[2] / "print"

# Chessboard: 10 x 7 squares -> 9 x 6 inner corners. 250 x 175 mm fits A4 and US Letter landscape.
CHESS_COLS, CHESS_ROWS, CHESS_SQUARE_MM = 10, 7, 25.0

# ArUco: 4x4 dictionary, ids 0..3, 80 mm black square.
ARUCO_DICT = cv2.aruco.DICT_4X4_50
ARUCO_IDS = (0, 1, 2, 3)
ARUCO_SIZE_MM = 80.0


def _scale_bar(c: canvas.Canvas, x: float, y: float) -> None:
    """A 100 mm bar with 10 mm ticks, its left end at (x, y) in points."""
    c.setLineWidth(0.6)
    c.line(x, y, x + 100 * mm, y)
    for i in range(11):
        h = 3 * mm if i % 5 == 0 else 1.8 * mm
        c.line(x + i * 10 * mm, y, x + i * 10 * mm, y + h)
    c.setFont("Helvetica", 8)
    c.drawString(x, y - 4 * mm, "0")
    c.drawRightString(x + 100 * mm, y - 4 * mm, "100 mm: measure this; it must be exactly 100 mm")


def chessboard(path: Path) -> None:
    page_w, page_h = landscape(A4)
    c = canvas.Canvas(str(path), pagesize=(page_w, page_h))
    c.setTitle("ElRobot calibration chessboard 9x6 inner corners, 25 mm")
    board_w, board_h = CHESS_COLS * CHESS_SQUARE_MM * mm, CHESS_ROWS * CHESS_SQUARE_MM * mm
    x0, y0 = (page_w - board_w) / 2, (page_h - board_h) / 2 + 6 * mm
    s = CHESS_SQUARE_MM * mm
    c.setFillColorRGB(0, 0, 0)
    for r in range(CHESS_ROWS):
        for col in range(CHESS_COLS):
            if (r + col) % 2 == 0:
                c.rect(x0 + col * s, y0 + r * s, s, s, stroke=0, fill=1)
    c.setFont("Helvetica", 8)
    c.drawString(x0, y0 + board_h + 3 * mm,
                 f"Chessboard {CHESS_COLS}x{CHESS_ROWS} squares = {CHESS_COLS - 1}x{CHESS_ROWS - 1} inner corners, "
                 f"square {CHESS_SQUARE_MM:g} mm. Print at 100% (Actual size). Glue flat to rigid board.")
    _scale_bar(c, x0, y0 - 9 * mm)
    c.showPage()
    c.save()


def _marker_bits(marker_id: int) -> np.ndarray:
    """The marker as a (n+2)x(n+2) array of 0/1 cells including its black border."""
    d = cv2.aruco.getPredefinedDictionary(ARUCO_DICT)
    cells = d.markerSize + 2
    img = cv2.aruco.generateImageMarker(d, marker_id, cells, borderBits=1)
    return (img > 127).astype(np.uint8)  # 1 = white


def aruco_sheet(path: Path) -> None:
    page_w, page_h = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle("ElRobot table markers DICT_4X4_50 ids 0-3, 80 mm")
    size = ARUCO_SIZE_MM * mm
    per_page = 2
    for i, mid in enumerate(ARUCO_IDS):
        slot = i % per_page
        x0 = (page_w - size) / 2
        y0 = page_h - (slot + 1) * (page_h / per_page) + (page_h / per_page - size) / 2 + 5 * mm
        bits = _marker_bits(mid)
        n = bits.shape[0]
        cell = size / n
        c.setFillColorRGB(0, 0, 0)
        for r in range(n):
            for col in range(n):
                if bits[r, col] == 0:
                    # image row 0 is the top; PDF y grows upward
                    c.rect(x0 + col * cell, y0 + (n - 1 - r) * cell, cell, cell, stroke=0, fill=1)
        # Centre ticks in the white quiet zone (line them up to find the centre without marking the marker).
        c.setLineWidth(0.5)
        cx, cy, q = x0 + size / 2, y0 + size / 2, 6 * mm
        c.line(cx, y0 - q, cx, y0 - 1.5 * mm)
        c.line(cx, y0 + size + 1.5 * mm, cx, y0 + size + q)
        c.line(x0 - q, cy, x0 - 1.5 * mm, cy)
        c.line(x0 + size + 1.5 * mm, cy, x0 + size + q, cy)
        # Cut line: keep >= 10 mm white around the black square.
        c.setDash(2, 2)
        c.setStrokeColorRGB(0.6, 0.6, 0.6)
        c.rect(x0 - 12 * mm, y0 - 12 * mm, size + 24 * mm, size + 24 * mm, stroke=1, fill=0)
        c.setDash()
        c.setStrokeColorRGB(0, 0, 0)
        c.setFont("Helvetica-Bold", 11)
        c.drawCentredString(cx, y0 - 18 * mm, f"ID {mid}   (DICT_4X4_50, {ARUCO_SIZE_MM:g} mm)")
        if slot == per_page - 1 or i == len(ARUCO_IDS) - 1:
            _scale_bar(c, (page_w - 100 * mm) / 2, 12 * mm)
            c.showPage()
    c.save()


def main() -> None:
    OUT.mkdir(exist_ok=True)
    chessboard(OUT / "chessboard.pdf")
    aruco_sheet(OUT / "aruco_markers.pdf")
    print(f"wrote {OUT / 'chessboard.pdf'} and {OUT / 'aruco_markers.pdf'}")


if __name__ == "__main__":
    main()
