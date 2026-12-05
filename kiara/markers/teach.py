"""Build the marker grid on the table and teach its link to the arm. Nothing here moves the arm.

    uv run python -m kiara.markers.teach grid               # detect the markers, save the grid, draw the overlay
    uv run python -m kiara.markers.teach touch --marker 1   # tool tip is on marker 1's centre cross: record it
    uv run python -m kiara.markers.teach touch --marker 1 --corner 3   # ... on a corner of its black square
    uv run python -m kiara.markers.teach touch --grid 0.10 -0.05   # ... or on any point with known grid x y (m)
    uv run python -m kiara.markers.teach fit                # grid -> arm; installs the world camera's table mapping
    uv run python -m kiara.markers.teach camera             # camera position from the chessboard + markers (heights)
    uv run python -m kiara.markers.teach point pad_a        # name the spot the tool tip is on now
    uv run python -m kiara.markers.teach points             # list named points
    uv run python -m kiara.markers.teach clear              # forget the taught samples

`touch` and `point` read the arm's own pose (GET /arms), so the arm can be hand-guided with torque off or driven
there. `fit` needs at least 3 touches, rms within 12 mm and the worst within 20 mm, before it installs
calibration/world_table_homography.yaml (the file the UI grid, click-to-table and the MCP tools use).
The same steps are buttons in the web UI (http://127.0.0.1:8030), which calls the functions below.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

import cv2
import numpy as np
import yaml

from kiara.arm.client import ArmClient, ArmError
from kiara.camera.client import CameraClient
from kiara.camcal import table_camera
from kiara.config.settings import CALIB_DIR, DATA_DIR, REPO_ROOT, WORLD_URL
from kiara.mapping.table_homography import DEFAULT_PATH as H_FILE
from kiara.markers.grid import GRID_FILE, Grid, draw
from kiara.markers.table_tags import detect, fit_plane

AGREE_MM = 20.0  # worst touch; the arm itself is good to 1-2 cm
RMS_MM = 12.0
MIN_SAMPLES = 3
TABLE_Z_M = 0.02  # a tool tip higher than this is probably not touching the table
OVERLAY = REPO_ROOT / "docs" / "img" / "table_grid_overlay.png"


class TeachError(ValueError):
    pass


def _need_grid() -> Grid:
    grid = Grid.load()
    if grid is None:
        raise TeachError(f"no {GRID_FILE.name} yet: measure the grid first")
    return grid


def _tip() -> tuple[float, float, float, str | None, list[int]]:
    state = ArmClient().state()
    if not state.get("pose"):  # the IK service gives no pose for an arm whose servo arcs are not frozen in Station
        raise ArmError("not_calibrated", "the arm reports no pose: calibrate it in the Station UI "
                                         "(Calibration page, Auto Calibrate, Freeze)")
    p = state["pose"]["position"]
    warn = (f"tool tip reads z {p['z'] * 1000:.0f} mm; is it touching the table?"
            if abs(p["z"]) > TABLE_Z_M else None)
    return p["x"], p["y"], p["z"], warn, [j["steps"] for j in state["joints"]]


def _overlay(grid: Grid, img, dets) -> None:
    out = draw(img, grid, dets)
    OVERLAY.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(OVERLAY), cv2.resize(out, (1280, round(out.shape[0] * 1280 / out.shape[1]))))


def _find_board(img, grid: Grid, dets) -> bool:
    """Look for the chessboard in img and store its inner corners in grid coordinates (through the markers)."""
    from kiara.camcal.intrinsics import PATTERN, find_corners  # local: only needed here

    corners = find_corners(img)
    if corners is None:
        return False
    H = grid.pixel_to_grid(dets)
    pts = cv2.perspectiveTransform(corners.reshape(-1, 1, 2).astype(float), H).reshape(-1, 2)
    grid.board = {"pattern": list(PATTERN), "corners": [[float(x), float(y)] for x, y in pts]}
    return True


def measure_board() -> dict:
    """Find the chessboard lying on the table and offer some of its inner corners as touch targets.
    Needs a clear view of the board and the markers. Touches of earlier board corners are dropped."""
    grid = _need_grid()
    img = CameraClient().grab("world")
    dets = detect(img)
    if not any(i in grid.markers for i in dets):
        raise TeachError("none of the grid's markers is in view")
    if not _find_board(img, grid, dets):
        raise TeachError("no 9x6 chessboard seen: it must lie flat on the table, fully in the world camera's view")
    grid.samples = [s for s in grid.samples if not str(s.get("target") or "").startswith("b")]
    grid.skipped = [i for i in grid.skipped if not i.startswith("b")]
    _refit(grid)
    grid.save()
    _overlay(grid, img, dets)
    return {"board": True, "n_targets": sum(t["id"].startswith("b") for t in grid.targets())}


def measure_grid(reset: bool = False) -> dict:
    """Detect the markers in a fresh world frame and store their layout as the grid."""
    old = Grid.load()
    if old and old.samples and not reset:
        raise TeachError(f"the grid has {len(old.samples)} taught touches; re-measuring drops them "
                         "(needed when a marker was moved): confirm with reset")
    img = CameraClient().grab("world")
    dets = detect(img)
    if len(dets) < 2:
        raise TeachError(f"need at least two markers in the world camera's view, saw {sorted(dets)}")
    plane = fit_plane(dets, (img.shape[1], img.shape[0]))
    grid = Grid.from_plane(plane)
    if old:
        grid.roi = old.roi
    board = _find_board(img, grid, dets)
    grid.save()
    _overlay(grid, img, dets)
    return {"markers": {i: grid.markers[i] for i in sorted(grid.markers)}, "corner_rms_mm": plane.corner_rms_mm,
            "board": board}


def measure_camera(square_mm: float = 25.0, img=None) -> dict:
    """World camera lens and position from one frame of the chessboard and the markers on the table (the board may
    be partly covered). Writes calibration/world_camera.yaml and puts the camera into the installed table mapping,
    which then also maps points above the table; fit() does the same from then on. The grid, its touches and the
    mapping's table-level homography are left alone.
    With calibration/world_cam.yaml (multi-view intrinsics at this frame size) its lens is kept.
    img: a stored world frame to use instead of a fresh one."""
    img = CameraClient().grab("world") if img is None else img
    lens, f = None, CALIB_DIR / "world_cam.yaml"
    if f.exists():
        d = yaml.safe_load(f.read_text())
        if list(d["image_size"]) == [img.shape[1], img.shape[0]]:
            lens = (np.array(d["K"]), np.array(d["dist"]))
    try:
        cam = table_camera.fit(img, square_mm / 1000, lens=lens)
    except ValueError as e:
        raise TeachError(str(e)) from e
    cam.meta["frames_from"] = WORLD_URL or "station"
    cam.save()
    (DATA_DIR / "calib").mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(DATA_DIR / "calib" / "table_camera.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    out = dict(cam.meta)
    grid = Grid.load()
    if grid:  # how far the camera model's marker layout is from the grid's (homography) one
        out["layout_vs_grid_mm"] = {i: round(float(np.linalg.norm(np.subtract(m["center"], grid.markers[i]["center"]))
                                                   * 1000), 1) for i, m in cam.markers.items() if i in grid.markers}
    out["installed"] = False
    if grid and grid.registration and H_FILE.exists():
        d = yaml.safe_load(H_FILE.read_text())
        # the stored fit must be the installed one (touches since the last install change it)
        if (d.get("n_points"), d.get("yaw_scale", 1.0)) == (grid.registration["n_samples"], grid.registration.get("yaw_scale", 1.0)) \
                and list(d["image_size"]) == [img.shape[1], img.shape[0]]:
            d = {k: v for k, v in d.items() if k not in ("camera_centre", "camera_pose_from", "camera_model")}
            H_FILE.write_text(yaml.safe_dump(d | _camera_block(grid, grid.registration, img, table_camera.detect(img)),
                                             sort_keys=False))
            out["installed"] = True
    out["message"] = (f"camera {cam.meta['centre_m'][2] * 1000:.0f} mm above the table, looking down "
                      f"{cam.meta['tilt_below_horizon_deg']:.0f} deg; fit {cam.meta['rms_checker_px']:.1f} px (board, "
                      f"{cam.meta['checker_corners']} corners) / {cam.meta['rms_markers_px']:.1f} px (markers); lens from "
                      f"{cam.meta['lens']}, " + ("used for every pixel" if cam.meta["lens_ok"] else
                                                   "not trusted: only the camera's position is used (heights)")
                      + (". The table mapping now takes heights." if out["installed"]
                         else ". Fit and install to put it into the table mapping."))
    return out


def _camera_block(grid: Grid, reg: dict, img, dets) -> dict:
    """The calibrated camera in the frame of the installed mapping (arm frame with true bearings), for points above
    the table. Its pose is refreshed from the markers in this frame when they are seen."""
    cam = table_camera.TableCamera.load()
    if (cam is None or tuple(cam.image_size) != (img.shape[1], img.shape[0])
            or cam.meta.get("frames_from") != (WORLD_URL or "station")):  # another camera's calibration
        return {}
    R, t, used = cam.pose(dets, {i: grid.corners(i) for i in grid.markers})
    Rr, tr = np.eye(3), np.r_[reg["t"], 0.0]
    Rr[:2, :2] = reg["R"]
    Ra = R @ Rr.T  # x_cam = R X_grid + t and X_arm = Rr X_grid + tr
    ta = t - Ra @ tr
    out = {"camera_centre": [float(v) for v in -Ra.T @ ta],
           "camera_pose_from": f"markers {used} in the fit frame" if used else "the camera calibration frame"}
    if cam.meta.get("lens_ok"):
        out["camera_model"] = {"K": cam.K.tolist(), "dist": cam.dist.tolist(), "R": Ra.tolist(), "t": ta.tolist()}
    return out


def _refit(grid: Grid) -> None:
    """Keep the stored fit and its residuals in step with the touches (the mapping file is only written by fit)."""
    if len(grid.samples) >= 2:
        grid.fit_arm()
    else:
        grid.registration = {}


def _target(grid: Grid, target: str) -> dict:
    for t in grid.targets():
        if t["id"] == target:
            return t
    raise TeachError(f"no touch target '{target}' (markers {sorted(grid.markers)}; ids look like m1 or m1c3)")


def touch(target: str | None = None, grid_xy: tuple[float, float] | None = None) -> dict:
    """The tool tip is on a touch target (Grid.targets) or on grid_xy: pair that grid point with the arm's x, y."""
    grid = _need_grid()
    if (target is None) == (grid_xy is None):
        raise TeachError("give exactly one of a touch target or a grid point")
    if target is not None:
        t = _target(grid, target)
    else:
        t = {"id": None, "label": f"grid {grid_xy[0]:.3f} {grid_xy[1]:.3f}", "grid": [float(c) for c in grid_xy]}
    x, y, z, warn, steps = _tip()
    grid.samples = [s for s in grid.samples if s["label"] != t["label"]]  # touching a point again replaces it
    # motor_steps are the raw servo positions: they stay true if the arm is calibrated again in Station
    grid.samples.append({"target": t["id"], "label": t["label"], "grid": t["grid"], "arm": [x, y], "z": z,
                         "motor_steps": steps,
                         "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    grid.skipped = [i for i in grid.skipped if i != t["id"]]
    _refit(grid)
    grid.save()
    return {"label": t["label"], "grid": t["grid"], "arm": [x, y], "z": z, "warning": warn,
            "n_samples": len(grid.samples)}


def skip(target: str, skipped: bool = True) -> dict:
    """Mark a touch target as out of the arm's reach (or take that back). A stored touch of it is dropped."""
    grid = _need_grid()
    t = _target(grid, target)
    grid.skipped = [i for i in grid.skipped if i != target] + ([target] if skipped else [])
    if skipped:
        grid.samples = [s for s in grid.samples if s.get("target") != target]
        _refit(grid)
    grid.save()
    return {"label": t["label"], "skipped": skipped}


def fit(H_pixel_grid=None) -> dict:
    """Fit grid -> arm from the touches; install the pixel -> arm table mapping when the touches agree.
    H_pixel_grid: a stored pixel -> grid homography to use instead of detecting the markers now."""
    grid = _need_grid()
    try:
        reg = grid.fit_arm()
    except ValueError as e:
        raise TeachError(str(e)) from e
    grid.save()
    worst = max(reg["residual_mm"])
    rms = (sum(r * r for r in reg["residual_mm"]) / reg["n_samples"]) ** 0.5
    out = {"samples": [{"label": s["label"], "residual_mm": r} for s, r in zip(grid.samples, reg["residual_mm"])],
           "scale": reg["scale"], "model": reg["model"], "worst_mm": worst, "rms_mm": rms, "installed": False}
    if reg["n_samples"] < MIN_SAMPLES or worst > AGREE_MM or rms > RMS_MM:
        out["message"] = (f"not installed: needs >= {MIN_SAMPLES} touches, rms within {RMS_MM:.0f} mm and worst "
                          f"within {AGREE_MM:.0f} mm (have {reg['n_samples']}, rms {rms:.1f}, worst {worst:.1f} mm)")
        return out
    img = CameraClient().grab("world")
    seen = detect(img)
    dets = seen if H_pixel_grid is None else {}
    try:
        H = grid.pixel_to_arm(dets, H_pixel_grid)
    except ValueError as e:
        raise TeachError(str(e)) from e
    if H_FILE.exists():
        H_FILE.with_name("world_table_homography.before.yaml").write_text(H_FILE.read_text())
    H_FILE.write_text(yaml.safe_dump({
        "description": "pixel (u, v) -> arm table point (x, y) [m], world camera, table level (z = 0); "
                       "from the marker grid + taught touches", "camera": "world",
        "image_size": [img.shape[1], img.shape[0]], "H_pixel_to_table": H.tolist(),
        "yaw_scale": reg.get("yaw_scale", 1.0),
        "n_points": reg["n_samples"], "model": reg["model"], "residual_mm_rms": rms,
        "residual_mm_mean": sum(reg["residual_mm"]) / reg["n_samples"],
        "residual_mm_max": worst, "leave_one_out_mm_mean": None, "source": f"calibration/{GRID_FILE.name}",
        "frames_from": WORLD_URL or "station"}
        | _camera_block(grid, reg, img, seen), sort_keys=False))
    if dets:
        _overlay(grid, img, dets)
    out |= {"installed": True, "message": f"installed {H_FILE.name}: {reg['model']} fit of {reg['n_samples']} touches, "
                                          f"rms {rms:.1f} mm, worst {worst:.1f} mm"}
    return out


def add_point(name: str) -> dict:
    """Store the spot the tool tip is on now under a name (grid and arm coordinates)."""
    grid = _need_grid()
    if not grid.registration:
        raise TeachError("no grid -> arm fit yet: touch at least 3 markers and fit first")
    if not name.strip():
        raise TeachError("the point needs a name")
    x, y, _, warn, _ = _tip()
    gx, gy = grid.to_grid(x, y)
    grid.points[name.strip()] = {"grid": [gx, gy], "arm": [x, y]}
    grid.save()
    return {"name": name.strip(), "grid": [gx, gy], "arm": [x, y], "warning": warn}


def remove_point(name: str) -> dict:
    grid = _need_grid()
    grid.points.pop(name, None)
    grid.save()
    return {"points": grid.points}


def clear() -> dict:
    grid = _need_grid()
    grid.samples, grid.registration, grid.skipped = [], {}, []
    grid.save()
    return {"n_samples": 0}


def status() -> dict:
    grid = Grid.load()
    if grid is None:
        return {"grid": False}
    res = dict(zip((s["label"] for s in grid.samples), grid.registration.get("residual_mm") or []))
    cam = table_camera.TableCamera.load()
    done = {s.get("target") for s in grid.samples}
    targets = [t | {"state": "touched" if t["id"] in done else "skipped" if t["id"] in grid.skipped else "todo",
                    "residual_mm": res.get(t["label"]) if t["id"] in done else None} for t in grid.targets()]
    return {"grid": True, "markers": {i: grid.markers[i] for i in sorted(grid.markers)}, "samples": grid.samples,
            "board": bool(grid.board), "targets": targets, "next": next((t["id"] for t in targets if t["state"] == "todo"), None),
            "registration": grid.registration, "points": grid.points, "roi": grid.roi_box(),
            "installed": H_FILE.exists(), "camera": cam.meta if cam else None, "min_samples": MIN_SAMPLES, "agree_mm": AGREE_MM, "rms_mm": RMS_MM}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grid")
    g.add_argument("--reset", action="store_true", help="re-measure the marker layout and drop taught samples")
    t = sub.add_parser("touch")
    t.add_argument("--marker", type=int, help="the tool tip is on this marker's centre")
    t.add_argument("--corner", type=int, choices=[1, 2, 3, 4], help="with --marker: that corner of its black square")
    t.add_argument("--grid", type=float, nargs=2, metavar=("X", "Y"), help="the tool tip is on this grid point (m)")
    sub.add_parser("fit")
    sub.add_parser("camera").add_argument("--square-mm", type=float, default=25.0, help="measured chessboard square")
    sub.add_parser("point").add_argument("name")
    sub.add_parser("points")
    sub.add_parser("clear")
    args = ap.parse_args()
    try:
        if args.cmd == "grid":
            r = measure_grid(args.reset)
            print(f"markers {sorted(r['markers'])}; corner fit {r['corner_rms_mm']:.1f} mm rms")
            for i, m in r["markers"].items():
                print(f"  marker {i}: grid x {m['center'][0]:+.3f}  y {m['center'][1]:+.3f}  "
                      f"turned {m['angle_deg']:+.1f} deg")
            print(f"wrote {GRID_FILE} and {OVERLAY}")
        elif args.cmd == "touch":
            target = None if args.marker is None else f"m{args.marker}" + (f"c{args.corner}" if args.corner else "")
            r = touch(target, tuple(args.grid) if args.grid else None)
            if r["warning"]:
                print(f"warning: {r['warning']}")
            print(f"{r['label']}: grid ({r['grid'][0]:+.3f}, {r['grid'][1]:+.3f}) <-> "
                  f"arm ({r['arm'][0]:+.3f}, {r['arm'][1]:+.3f}); {r['n_samples']} samples")
        elif args.cmd == "fit":
            r = fit()
            for s in r["samples"]:
                print(f"  {s['label']:<22} residual {s['residual_mm']:5.1f} mm")
            print(f"arm/grid size ratio {r['scale']:.3f}\n{r['message']}")
        elif args.cmd == "camera":
            r = measure_camera(args.square_mm)
            print(r["message"])
            print(f"  markers of one sheet {r['sheet_pair_mm']} mm apart (printed {r['sheet_pair_printed_mm']:g}); "
                  f"marker centres vs the grid: {r.get('layout_vs_grid_mm')} mm; {r['px_per_mm_table']} px/mm on the table")
        elif args.cmd == "point":
            r = add_point(args.name)
            print(f"{r['name']}: grid ({r['grid'][0]:+.3f}, {r['grid'][1]:+.3f})  "
                  f"arm ({r['arm'][0]:+.3f}, {r['arm'][1]:+.3f})")
        elif args.cmd == "points":
            for name, p in _need_grid().points.items():
                print(f"{name:<16} grid ({p['grid'][0]:+.3f}, {p['grid'][1]:+.3f})  "
                      f"arm ({p['arm'][0]:+.3f}, {p['arm'][1]:+.3f})")
        else:
            clear()
            print("taught samples cleared")
    except (TeachError, ArmError) as e:
        raise SystemExit(str(e)) from e


if __name__ == "__main__":
    main()
