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

## Cameras (Phase 0)

| Role | Station camera id | USB unique id | Notes |
|---|---|---|---|
| **World** | `efd6933351072d2a8004e1cffb19adb3` | `0x11400002c7f4a60` | Faces the arm from the front, sees the whole table |
| **Wrist** | `8a254c065fa9d880e991a116b63228cc` | `0x11100002c7f4a60` | On the gripper, jaw tip visible at the bottom of the frame |

Both are "KD-USB Cameras" (UVC 11391:19040). Station stored them at 298×224 (`resize_target: 224`). That's too coarse for calibration, so `resize_target` was raised to 480 (≈640×480). Intrinsics must be computed at the resolution the tools actually receive. If `resize_target` changes, recalibrate or scale K.

## Results

Filled in as each phase completes: camera ids, resolution, RMS reprojection error, marker positions, extrinsics, hand-eye error.
