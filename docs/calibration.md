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

## Bridge: arm self-calibration of the world camera (before printouts)

There are no printed targets yet, so the arm calibrates the world camera to the table plane itself:

1. **Find:** `kiara/visual_servo/wrist_center.py`. Hovering at z 0.05 and then 0.04, the arm makes two 1.5 cm probe moves to measure how the object's wrist-camera pixel shifts per metre (the image Jacobian). It then steps until the object sits in the jaw gap. No camera calibration is needed.
2. **Pick:** `kiara/manipulation/pick_place.py`. It approaches from the highest height that reaches the object (reach shrinks as the gripper rises: x ≤ 0.20 at z 0.08, ≤ 0.23 at z 0.05/0.06, ≤ 0.25 at z 0.02/0.03), lowers, closes, eases the grip by +0.02 and lifts.
3. **Place on a grid:** 3×4 table points, x ∈ {0.13, 0.17, 0.21}, y ∈ {−0.09, −0.03, 0.03, 0.09}. Each sample records the arm's **measured** pose and motor steps at release.
4. **Photograph:** the arm swings to PARK (0.02, 0.17, 0.08), out of the table view. The world camera detects the object (`kiara/detection/`).
5. **Fit:** `kiara/arm_camcal/fit.py`. Fits a RANSAC homography from pixel to table (x, y) and reports residuals and leave-one-out error. Output goes to `calibration/world_table_homography.yaml`, plus `overlay.png` with a 5 cm grid drawn back onto the image.

```bash
uv run python -m kiara.arm_camcal.collect --find green           # find + full grid
uv run python -m kiara.arm_camcal.collect --start 0.13 -0.09     # object already at a known point
uv run python -m kiara.arm_camcal.fit data/arm_camcal/<run>
```

Limits: the mapping holds at the object's centroid height (about 1 cm), and arm accuracy is about 1–2 cm (upstream). It was fitted at the 298×224 frame size; if Station's `resize_target` changes, scale the pixel side or re-run.

## Results

Filled in as each phase completes: camera ids, resolution, RMS reprojection error, marker positions, extrinsics, hand-eye error.

### Self-calibration v2 (hand-over, squeeze, gated detection, acceptance)

- **Start by hand-over:** `uv run python -m kiara.arm_camcal.collect --handover --color green`. The arm lowers its open jaws to grip height at (0.17, 0). You stand the flat green block on the table between the fingertips and press Enter. No first pick to miss.
- **Grip check:** the jaws close; if they stop at an opening of 0.04 or more (real grips stopped at about 0.19, empty at about 0.006), the object is held, and the jaws press 0.03 further. Easing them open dropped the block.
- **Release:** at 1 cm above grip height, open to grip + 0.35, wait 0.4 s, then rise in straight 1 cm steps.
- **Camera only watches:** the arm re-picks where it let go (its own position); the camera never steers it.
- **Gated detection:** from the 4th sample on, a homography fitted to the samples so far predicts the object's pixel. Only a blob within 45 px (at 640 px width) of it counts; scenery such as the box label is ignored. The chosen pixel is stored per sample as `object_px`.
- **Acceptance:** `fit.py` installs `calibration/world_table_homography.yaml` only with at least 6 points and every point within 12 mm of the map. The previous map is kept as `world_table_homography.before.yaml`. The candidate always goes to `<run>/homography.yaml` with `overlay.png`. The run fits itself at the end.
