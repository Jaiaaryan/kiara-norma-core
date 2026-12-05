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
| **World** | `9ea4cacd5be94751e1eea7be90bcf628` (was `efd69333…`) | `0x1100002c7f4a60` (was `0x114…`) | Faces the arm from the front, sees the whole table |
| **Wrist** | `aa4c8ea9314dc0a37e71742fe7c3d646` (was `8a254c06…`) | `0x1200002c7f4a60` (was `0x111…`) | On the gripper, jaw tip visible at the bottom of the frame |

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

## Table markers seen by the world camera (2026-12-04)

The four printed ArUco markers (DICT_4X4_50, ids 0–3, 80 mm) lie on the table and are detected in every world frame (298×224, about 20–30 px per marker). `kiara/markers/table_tags.py` fits all 16 corners jointly: one homography from image to table plane, plus each marker's position and turn, with every marker forced to be an 80 mm square.

| Result | Value |
|---|---|
| Corner fit | 1.1–1.3 mm RMS |
| Marker layout | rectangle 150 × 213 mm (0–1 150 mm, 0–2 213 mm, diagonals 256 / 263 mm), all markers within 1.5° of square |
| Camera (from the homography, principal point at centre, no distortion) | f ≈ 144 px (about 92° horizontal FOV), 36 cm above the table, tilted 44° down |

`kiara/markers/register.py` ties that plane to the arm frame with arm-placed cap samples. Only a rotation and offset (3 numbers) plus the cap's centroid height remain to solve. With the 2 samples from run 20261204T220229Z it gives:

- arm base at pixel (166, 89), which matches the base in the image;
- camera at about (0.50, −0.23, 0.36) in the arm frame;
- marker centres at about 0 (0.37, −0.04), 1 (0.23, +0.01), 2 (0.29, −0.24), 3 (0.15, −0.19).

Two samples 6 cm apart leave the rotation uncertain by several degrees, though. The overlay ([img/table_tags_overlay.png](img/table_tags_overlay.png)) shows the grid turned against the markers, so this is an estimate only. It is not installed as `world_table_homography.yaml`; that needs at least 3 samples within 12 mm. Re-run with more samples (or measured marker centres):

    uv run python -m kiara.markers.register data/arm_camcal/<run> [<run> ...]

Only marker 1 is within the arm's reach.

Camera ids follow the USB port. After a re-plug (2026-12-05) both changed; `CameraClient` now re-resolves roles by itself when an id disappears: the camera seeing the most table markers is the world camera.

## Camera resolution (2026-12-05)

Both cameras (0x11…, 0x12…) offer only raw modes (`420v`, `yuvs`), no MJPEG. The largest is 1920×1080 at 30 fps (16:9, crops the sensor); the largest 4:3 mode at 30 fps is 1440×1080 in `420v`. With `formats: []` Station took the lowest resolution at the highest fps (320×240) and resized it to 298×224. `station.yaml` now pins `1440x1080@30fps,420v` (fallbacks 1280×960 and 640×480) with `resize_target: 480`. Frames are now **640×480 at 30 fps**: same 4:3 view, about 2× the pixels per marker (an 80 mm marker is about 40–60 px wide). Everything pixel-based (marker fit, table map, wrist reference pixel) is redone at this size. Note: the `formats` entries must be objects (`- format: …`), not plain strings.

### Best resolution: 1920×1080 (2026-12-05)

At full size, 1440×1080 (4:3) and 1920×1080 (16:9) show the same scene at the same scale: an 80 mm marker is 133 px in both. The 16:9 mode adds 240 columns on each side, so it is strictly more view for the same detail. `station.yaml` now pins `1920x1080@30fps,420v` with `resize_target: 0` (no downscaling), with 1440×1080 and 1280×960 as fallbacks. The setting applies to both cameras.

| Mode (full size) | API frames/s | JPEG | Station CPU |
|---|---|---|---|
| 1920×1080 | about 24 | about 150 KB | 50–65 % |
| 1440×1080 | about 27 | about 110 KB | about 52 % |

Code changes for the bigger frames:
- marker detection upscales only frames under 1000 px wide;
- the UI shows a 960 px copy;
- `look` sends the chat a 1280 px image (pixel coordinates in its text stay full-frame);
- the wrist reference pixel is mapped by `to_ref_frame()`, which handles both 4:3 and 16:9 frames.

## Marker grid and taught link to the arm (2026-12-05)

The table grid is defined by the markers alone (`kiara/markers/grid.py`): origin at marker 0's centre, +X towards marker 1, Z up, metres. The marker layout is measured once from a world frame and stored in `calibration/table_grid.yaml`. After that, any frame that shows at least one marker gives pixel → grid, so the grid survives a moved camera as long as the markers stay where they are.

Layout measured at 1920×1080 (corner fit 0.2 mm RMS): the four marker centres form a 149 × 366 mm rectangle. Overlay: [img/table_grid_overlay.png](img/table_grid_overlay.png) (5 cm cells, labels in cm, red = grid +X, green = grid +Y).

The link grid → arm is taught by touching, not by measuring with a ruler:

    uv run python -m kiara.markers.teach grid               # detect the markers, save the grid, draw the overlay
    uv run python -m kiara.markers.teach touch --marker 1   # tool tip is on marker 1's centre cross: record it
    uv run python -m kiara.markers.teach touch --grid 0.10 -0.05   # or on any point with known grid x y (m)
    uv run python -m kiara.markers.teach fit                # grid -> arm; installs world_table_homography.yaml
    uv run python -m kiara.markers.teach point pad_a        # name the spot the tool tip is on now
    uv run python -m kiara.markers.teach points

1. Put the closed jaw tip on a marker's centre cross (hand-guide with torque off while holding the arm, or drive it there) and run `touch --marker N`. The command reads the arm's own tool point from `GET /arms`; it never moves the arm.
2. Repeat for at least 3 markers, 4 if the arm reaches them.
3. `fit` finds the rotation and offset grid → arm and prints each touch's residual and the arm/grid size ratio (1.000 = the arm agrees with the markers on distances). With at least 3 touches all within 8 mm it installs `calibration/world_table_homography.yaml`, which turns on the arm-frame grid in the UI, click-to-table and `pixel_to_table`. Restart `run-mcp.sh` so the MCP tools load it.
4. `point NAME` stores the current tool-tip position under a name (grid and arm coordinates) in `table_grid.yaml`.

If a marker is moved, run `teach grid --reset` and touch again. If only the camera moved, run `teach fit` again to refresh the installed mapping.

Until the link is taught, the UI overlay shows the marker grid in grid coordinates.

## Doing it from the web UI (2026-12-05)

Everything above is also in the console at http://127.0.0.1:8030 (`bash scripts/run-mcp.sh`, which stops a previous copy of itself on the port first), so it is repeatable without a shell. The console has three tabs: **Operate** (both cameras, arm state, tool calls), **Teach table grid** and **Calibrate cameras**; each procedure tab is a numbered list of steps that tick off as they are done and shows only the camera it needs.

**Cameras panel**

- *detections*, *table grid*: overlays on the feeds. The grid is the marker grid until the arm link is taught, then the arm-frame grid.
- *work area only*: the world view is cut to the work area (the rectangle around the markers' outer edges plus 1 cm; override with `roi: [xmin, ymin, xmax, ymax]` in `calibration/table_grid.yaml`). Everything outside is blacked out and detections outside it are dropped. The MCP tools `look` and `find_objects` always drop world detections outside the work area.
- Clicking the world image reads the full-frame pixel, the grid coordinates and, once taught, the arm coordinates. It works in the cropped view too.

**Table grid and teaching panel**

1. *Measure grid from markers*: only needed the first time or after a marker moved (it asks before dropping touches).
2. Hold the arm, press *Release torque* (it asks first; the arm drops when released).
3. The world image shows every touch point (marker centres, then the 4 corners of each black square: 20 in all) and a red cross-hair on the current one. Put the closed jaw tip on it and press *Tip is on it: record*; if the arm cannot get there press *Can't reach it: skip*. The next point is selected automatically; click a chip to pick or redo one. Residuals update after every touch. At least 3 points; more is better.
4. *Fit and install*: shows each touch's residual and the arm/grid size ratio. With 6 or more touches the fit is affine (it also takes up the arm reading distances a few percent long). Installs the mapping when the touches fit with rms within 12 mm and the worst within 20 mm. A bad touch can be redone by pressing its button again.
5. *Hold torque* when done.
6. *Save point at the tool tip*: type a name, put the tip on the spot, press. Points are listed with grid and arm coordinates.

**Camera calibration panel** (`kiara/camcal/intrinsics.py`)

1. Choose the camera, tick *show board detection* (coloured corners appear on that camera's feed when the whole 9×6 board is seen; orange outlines mark the views already stored).
2. Tick *auto-capture every 2 s* and move the board: near and far, tilted about ±30°, into every corner of the image. A view is stored only when the whole board is seen and it differs from the stored views. It stops at 30 views. *Capture view* takes one by hand.
3. Enter the measured square size and press *Calibrate*. Target RMS below 0.5 px. The three worst views are listed; if the RMS is high, *Clear views* and shoot again.

Output: `calibration/{world,wrist}_cam.yaml` (K, distortion, RMS). Corner pixels are kept in `data/calib/<camera>/views.json`; the JPEGs next to it are gitignored. The intrinsics are not yet applied to the grid mapping (lens distortion is still ignored there); that is the next step once both cameras are calibrated.

### First taught fit (2026-12-05)

All 20 points touched by hand-guiding the closed jaw tip (torque off). Result installed as `calibration/world_table_homography.yaml`:

| | |
|---|---|
| Fit | affine, 20 touches, rms 9.2 mm, worst 16.7 mm |
| Rigid fit of the same touches | rms 21.7 mm, worst 31.7 mm |
| Arm vs markers | the arm reads distances 6 % (one axis) to 10 % (other axis) long; the 80 mm marker sides read 78–96 mm |
| Correction made | the arm readings of `m3c3` and `m3c4` were swapped (touched in the opposite order; 74 / 85 mm residuals before, 17 / 6 mm after). Noted on both samples in `table_grid.yaml` |

The size error is in the arm's own pose readout, not in the camera or the markers. Not yet checked by driving the arm to a marker.

**Cause found: the base servo's calibrated arc is short.** `bash scripts/check-arm-calibration.sh` compares each servo's frozen arc with the URDF joint range (the IK service maps one onto the other linearly):

| Motor | Calibrated arc | URDF range | Angle reads |
|---|---|---|---|
| 1 (base yaw) | 155.6° | 177.7° | +14.2 % |
| 5 | 328.4° | 336.4° | +2.5 % |
| 7 | 329.2° | 340.1° | +3.3 % |
| 8 (gripper) | 136.9° | 126.2° | −7.8 % |
| 2, 3, 4, 6 | within 3° | | within 1.5 % |

A fit of the 20 touches with a free base-yaw scale finds 1.140 on its own, the same 14 % (residual 6.3 mm rms against 21.7 mm rigid). So the base was not swept to both stops during Auto Calibrate, the arm reads its base rotation 14 % too large, and commanded moves are off sideways by the same amount. Fix: Auto Calibrate again in Station, turning the base (and joints 5, 7) fully to both stops, check with the script, then touch the points again. Touches now also store the raw motor steps.

### Chessboard corners as touch points (2026-12-05)

A 9×6 chessboard lying flat on the table between the markers gives touch points inside the work area. *Find chessboard on the table* (Teach tab, step 1; also done by *Measure grid*) detects it in the world camera, maps its inner corners into grid coordinates through the markers and stores them in `table_grid.yaml` (`board`). 15 of them (columns 1, 3, 5, 7, 9 × rows 1, 4, 6) are offered as touch targets `b<col><row>`, ahead of the marker centres and corners. The board must be flat paper on the table: a board on 5 mm foam would sit about 5 mm off in the camera's mapping. If the board is moved, press the button again (its earlier touches are dropped).

### Second taught fit, with chessboard corners, and a driven check (2026-12-05)

Arm calibrated again in Station first. `check-arm-calibration.sh`: base motor arc 160.3° against 177.7° (still reads +10.9 %), motors 5 and 7 now within 4.4°, gripper arc 13.9° long.

20 touches with a vertical gripper, middle of the jaw tip edge: 10 chessboard corners, 10 marker points (15 targets skipped as out of reach).

| Fit of the 20 touches | rms | worst | leave-one-out rms |
|---|---|---|---|
| rigid | 10.6 mm | 21.9 mm | 11.8 mm |
| affine (installed) | 8.9 mm | 18.5 mm | 10.7 mm |
| rigid + base-yaw scale (found 1.074) | 5.3 mm | 10.0 mm | 6.0 mm |
| affine, the 10 chessboard corners only | 2.4 mm | 4.4 mm | |

The touches agree with each other to 2–4 mm inside the board; the error grows towards the base (columns 7 and 9, arm x about 0.10) and out at the markers.

**Driven check.** The arm was driven (vertical gripper, speed 200 / accel 10) to the recorded arm coordinates of `b40`, `b43` and `b65`, 12 mm above the table, and photographed: [img/verify_touch_points_driven.jpg](img/verify_touch_points_driven.jpg) (red cross = the corner in the camera's mapping). All moves `reached`; the pose read back 2–5 mm short of the commanded x. In all three the jaw tip sits over the corner to within about 5 mm by eye. The IK chose a different joint configuration from the hand-guided one (wrist roll about 90° different) and still came back to the same spot.

### Base yaw scale in the fit; Drive tab (2026-12-05)

The base cannot turn as far as the arm model says (something blocks it), so its calibrated arc stays at 160.3° against 177.7° and every bearing around the base reads too large. The fit now handles that itself: from 6 touches on it is a rotation and offset plus one more number, the base's yaw scale (`Grid.fit_arm`, model `yaw`). The mapping file carries it as `yaw_scale` and `TableMapping` applies it after the homography.

| Fit of the same 20 touches | rms | worst | leave-one-out rms |
|---|---|---|---|
| affine (before) | 8.9 mm | 18.5 mm | 10.7 mm |
| rotation + offset + yaw scale 1.074 (installed) | 5.3 mm | 10.0 mm | 6.0 mm |

**Drive to a point** tab in the console: click a spot on the world image (it shows the arm coordinates and whether the arm reaches it at the chosen height; nothing moves), choose the jaw-tip height, press *Drive there*. The arm goes up, across and down with a vertical gripper. *Lower to 1 cm here* brings the tip down over the same spot; *Park the arm aside* clears the view.

## Parts taken from Bernd's branch: camera from the table, heights, pins, phone camera (2026-12-05)

Source: `origin/beklein/pcb-bench-twin` (`sim/benchsim/topcam.py`, `vision.py`). That branch has no measured link from image to arm (arm bases are typed into a yaml, servo zeros are placeholders), so our taught grid → arm fit stays. Taken over:

| Part | Where | Use |
|---|---|---|
| One-frame camera fit (chessboard + markers, joint) | `kiara/camcal/table_camera.py` | Camera position and, when it fits well enough, the lens |
| Chessboard finder for a partly covered board | same, `find_checker` | The fit works with the arm and a PCB on the board |
| Pose refresh from the markers in view | same, `TableCamera.pose` | `teach fit` uses the pose of the fit frame when the markers are seen |
| Mapping at any height | `kiara/mapping/table_homography.py` (`z` argument, `top_view`) | Tops of objects, board surfaces |
| Top view with mm grid, pad / pin / hole snapping | `kiara/detection/pins.py`, MCP `look_top`, `snap_to_pin` | Contacts on a board |
| Network camera as world camera | `kiara/camera/client.py`, `KIARA_WORLD_URL` | His phone above the table |

**Camera from the table.** Teach tab, *Camera position from the table*, or `uv run python -m kiara.markers.teach camera`. It needs at least 20 chessboard corners and 2 markers in view, writes `calibration/world_camera.yaml`, and puts the camera into the installed mapping. The grid, the touches and the table-level homography are not changed.

Result on the Station world camera (frame in `data/calib/table_camera.jpg`, arm and HAT on the board, 37 of 54 corners found):

| | |
|---|---|
| Fit | 1.4 px (board), 2.5 px (markers). Bernd's phone, straight down: 0.35 / 0.45 px |
| Camera | 356 mm above the table, looking down 43°, 0.51 m in front of the base; horizontal field of view 108° |
| Resolution on the table | 1.1 px/mm at the middle of the markers, 1.3 px/mm at the HAT |
| Lens | not trusted (`lens_ok: false`, limit 0.8 px): only the camera position is used |
| Check against the print (two markers per sheet, centres 148.5 mm apart) | markers 0–1: 148.3 mm, markers 2–3: 152.1 mm. The plain homography gives 148.5 and 149.0 mm |

One flat target seen once at a slant does not pin this lens down: with the square scale or a second distortion term left free the same frame gives a camera 3 cm lower and markers 0–1 at 144.8 mm. The camera position is therefore good to about 3 cm. For a point 18 mm above the table that is about 2 mm; without the height the same point is 15 mm off.

To get a trusted lens for this camera: Calibrate cameras tab, 10 or more board views of the world camera, *Calibrate* (writes `world_cam.yaml`), then *Camera position from the table* again. The mapping then casts every pixel through the lens model (`camera_model` in the mapping file).

**Heights.** `TableMapping.pixel_to_table(u, v, z=...)`, MCP `pixel_to_table(u, v, height)`. With only the camera position the table point from the homography is pulled towards the point below the camera by z / camera height. Top view of the table through the installed mapping (5 cm grid in arm mm, +X up, +Y left): [img/top_view_table.png](img/top_view_table.png).

**Pins.** MCP `look_top(x, y, size_mm, height_mm)` returns the board surface from straight above with a millimetre grid in arm coordinates and a list of pad-like features; `snap_to_pin(x, y, height_mm, radius_mm)` moves a coarse point to the nearest metal blob or hole. Checked on a drawn board (three pads 5 mm apart found and snapped to within 0.4 mm). On the real HAT with the Station camera it does not work: at 1.3 px/mm a 2.54 mm pin is 3 pixels and the feature list is noise ([img/top_view_hat_station_cam.png](img/top_view_hat_station_cam.png)). It needs about 4 px/mm, which is what the phone above the table gives.

**Phone as world camera.** Set `KIARA_WORLD_URL=http://<phone>:8080/shot.jpg` before `bash scripts/run-mcp.sh` (IP Webcam app; the MJPEG stream `/video` next to it is read, the snapshot is the fallback). Empty means Station's world camera. Checked against a local stand-in server only: the phone at 192.168.1.192 was not reachable from this Mac (on 10.172.x) on 2026-12-05. After switching camera: *Camera position from the table*, then *Fit and install* (no new touches needed as long as the markers have not moved). A camera calibration made with another camera is ignored (`frames_from`).
