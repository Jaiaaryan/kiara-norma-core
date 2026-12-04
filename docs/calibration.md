# Camera calibration: how-to and results

## Printing (Phase 1)

| File | What | Use |
|---|---|---|
| [print/chessboard.pdf](../print/chessboard.pdf) | 10×7 squares = **9×6 inner corners**, 25 mm squares, A4/Letter landscape | Intrinsics of both cameras, and the wrist hand-eye calibration |
| [print/aruco_markers.pdf](../print/aruco_markers.pdf) | `DICT_4X4_50` **IDs 0–3**, 80 mm black squares, 2 per page | Table markers that tie the world camera to the arm base frame |

1. Print at **100% / Actual size**. Turn off "Fit to page" and "Scale".
2. Measure the 100 mm scale bar. If it isn't 100 ± 0.5 mm, fix the printer scaling and print again. Also measure one chessboard square and write it down here. The calibration uses that measured value.
3. Glue the chessboard **flat** to rigid board (foam board or thick cardboard). A warped board ruins the intrinsics.
4. Cut the markers along the dashed line so the white border stays at least 10 mm wide. The small ticks in the white border point at the marker centre, which is what you measure.

Regenerate with `uv run python -m kiara.printables`. Detection of both PDFs was checked with OpenCV: 54/54 chessboard corners and marker IDs found.

## Measured values

| Item | Value |
|---|---|
| Scale bar (chessboard sheet) | _TBD mm_ |
| Chessboard square | _TBD mm_ |
| Marker black square (each) | _TBD mm_ |

## Results

Filled in as each phase completes: camera ids, resolution, RMS reprojection error, marker positions, extrinsics, hand-eye error.
