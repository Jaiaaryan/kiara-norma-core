"""Build the marker grid on the table and teach its link to the arm. Nothing here moves the arm.

    uv run python -m kiara.markers.teach grid               # detect the markers, save the grid, draw the overlay
    uv run python -m kiara.markers.teach touch --marker 1   # tool tip is on marker 1's centre cross: record it
    uv run python -m kiara.markers.teach touch --grid 0.10 -0.05   # ... or on any point with known grid x y (m)
    uv run python -m kiara.markers.teach fit                # grid -> arm; installs the world camera's table mapping
    uv run python -m kiara.markers.teach point pad_a        # name the spot the tool tip is on now
    uv run python -m kiara.markers.teach points             # list named points
    uv run python -m kiara.markers.teach clear              # forget the taught samples

`touch` and `point` read the arm's own pose (GET /arms), so the arm can be hand-guided with torque off or driven
there. `fit` needs at least 3 touches, all within 8 mm of the fit, before it installs
calibration/world_table_homography.yaml (the file the UI grid, click-to-table and the MCP tools use).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

import cv2
import yaml

from kiara.arm.client import ArmClient
from kiara.camera.client import CameraClient
from kiara.config.settings import REPO_ROOT
from kiara.mapping.table_homography import DEFAULT_PATH as H_FILE
from kiara.markers.grid import GRID_FILE, Grid, draw
from kiara.markers.table_tags import detect, fit_plane

AGREE_MM = 8.0
MIN_SAMPLES = 3
TABLE_Z_M = 0.02  # a tool tip higher than this is probably not touching the table
OVERLAY = REPO_ROOT / "docs" / "img" / "table_grid_overlay.png"


def _need_grid() -> Grid:
    grid = Grid.load()
    if grid is None:
        raise SystemExit(f"no {GRID_FILE.name} yet: run `teach grid` first")
    return grid


def _tip() -> tuple[float, float, float]:
    p = ArmClient().state()["pose"]["position"]
    if abs(p["z"]) > TABLE_Z_M:
        print(f"warning: tool tip reads z {p['z'] * 1000:.0f} mm; is it touching the table?")
    return p["x"], p["y"], p["z"]


def _overlay(grid: Grid, img=None, dets=None) -> None:
    img = CameraClient().grab("world") if img is None else img
    out = draw(img, grid, detect(img) if dets is None else dets)
    OVERLAY.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(OVERLAY), cv2.resize(out, (1280, round(out.shape[0] * 1280 / out.shape[1]))))
    print(f"wrote {OVERLAY}")


def cmd_grid(args) -> None:
    old = Grid.load()
    if old and old.samples and not args.reset:
        raise SystemExit(f"{GRID_FILE.name} has {len(old.samples)} taught samples; `grid --reset` drops them "
                         "(needed when a marker was moved)")
    img = CameraClient().grab("world")
    dets = detect(img)
    plane = fit_plane(dets, (img.shape[1], img.shape[0]))
    grid = Grid.from_plane(plane)
    grid.save()
    print(f"markers {sorted(dets)}; corner fit {plane.corner_rms_mm:.1f} mm rms")
    for i, m in sorted(grid.markers.items()):
        print(f"  marker {i}: grid x {m['center'][0]:+.3f}  y {m['center'][1]:+.3f}  turned {m['angle_deg']:+.1f} deg")
    _overlay(grid, img, dets)


def cmd_touch(args) -> None:
    grid = _need_grid()
    if (args.marker is None) == (args.grid is None):
        raise SystemExit("give exactly one of --marker N or --grid X Y")
    if args.marker is not None and args.marker not in grid.markers:
        raise SystemExit(f"marker {args.marker} is not in the grid ({sorted(grid.markers)})")
    g = grid.markers[args.marker]["center"] if args.marker is not None else args.grid
    label = f"marker {args.marker}" if args.marker is not None else f"grid {g[0]:.3f} {g[1]:.3f}"
    x, y, z = _tip()
    grid.samples = [s for s in grid.samples if s["label"] != label]  # touching a point again replaces it
    grid.samples.append({"label": label, "grid": [float(g[0]), float(g[1])], "arm": [x, y], "z": z,
                         "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    grid.save()
    print(f"{label}: grid ({g[0]:+.3f}, {g[1]:+.3f}) <-> arm ({x:+.3f}, {y:+.3f}); {len(grid.samples)} samples")


def cmd_fit(args) -> None:
    grid = _need_grid()
    reg = grid.fit_arm()
    grid.save()
    for s, r in zip(grid.samples, reg["residual_mm"]):
        print(f"  {s['label']:<22} residual {r:5.1f} mm")
    print(f"{reg['n_samples']} samples; arm/grid size ratio {reg['scale']:.3f}")
    worst = max(reg["residual_mm"])
    if reg["n_samples"] < MIN_SAMPLES or worst > AGREE_MM:
        print(f"not installed: needs >= {MIN_SAMPLES} samples within {AGREE_MM:.0f} mm "
              f"(have {reg['n_samples']}, worst {worst:.1f} mm)")
        return
    img = CameraClient().grab("world")
    dets = detect(img)
    if H_FILE.exists():
        H_FILE.with_name("world_table_homography.before.yaml").write_text(H_FILE.read_text())
    H_FILE.write_text(yaml.safe_dump({
        "description": "pixel (u, v) -> arm table point (x, y) [m], world camera, table level (z = 0); "
                       "from the marker grid + taught touches", "camera": "world",
        "image_size": [img.shape[1], img.shape[0]], "H_pixel_to_table": grid.pixel_to_arm(dets).tolist(),
        "n_points": reg["n_samples"], "residual_mm_mean": sum(reg["residual_mm"]) / reg["n_samples"],
        "residual_mm_max": worst, "leave_one_out_mm_mean": None, "source": str(GRID_FILE.relative_to(REPO_ROOT))},
        sort_keys=False))
    print(f"installed {H_FILE} (markers in view: {sorted(dets)})")
    _overlay(grid, img, dets)


def cmd_point(args) -> None:
    grid = _need_grid()
    if not grid.registration:
        raise SystemExit("no grid -> arm fit yet: run `teach fit` first")
    x, y, z = _tip()
    gx, gy = grid.to_grid(x, y)
    grid.points[args.name] = {"grid": [gx, gy], "arm": [x, y]}
    grid.save()
    print(f"{args.name}: grid ({gx:+.3f}, {gy:+.3f})  arm ({x:+.3f}, {y:+.3f})")


def cmd_points(args) -> None:
    for name, p in _need_grid().points.items():
        print(f"{name:<16} grid ({p['grid'][0]:+.3f}, {p['grid'][1]:+.3f})  arm ({p['arm'][0]:+.3f}, {p['arm'][1]:+.3f})")


def cmd_clear(args) -> None:
    grid = _need_grid()
    grid.samples, grid.registration = [], {}
    grid.save()
    print("taught samples cleared")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grid")
    g.add_argument("--reset", action="store_true", help="re-measure the marker layout and drop taught samples")
    g.set_defaults(fn=cmd_grid)
    t = sub.add_parser("touch")
    t.add_argument("--marker", type=int, help="the tool tip is on this marker's centre")
    t.add_argument("--grid", type=float, nargs=2, metavar=("X", "Y"), help="the tool tip is on this grid point (m)")
    t.set_defaults(fn=cmd_touch)
    sub.add_parser("fit").set_defaults(fn=cmd_fit)
    p = sub.add_parser("point")
    p.add_argument("name")
    p.set_defaults(fn=cmd_point)
    sub.add_parser("points").set_defaults(fn=cmd_points)
    sub.add_parser("clear").set_defaults(fn=cmd_clear)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
