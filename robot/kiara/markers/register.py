"""Tie the marker plane (kiara.markers.table_tags) to the arm frame, and save the world camera's table calibration.

    uv run python -m kiara.markers.register data/arm_camcal/<run> [<run> ...]

The marker plane already has the right scale and shape (16 corners of known 80 mm squares), so only a 2-D rotation
and offset remain: 3 numbers instead of the 8 a free homography needs. Arm-placed object samples (world pixel <->
arm x, y) fix them. The object's centroid sits some height above the table; that height is searched too, using the
camera pose recovered from the markers, so the parallax of a tall object does not bias the result.

Writes calibration/table_tags.yaml (marker plane, camera estimate, registration, marker centres in the arm frame)
and, when the fit passes, calibration/world_table_homography.yaml (pixel -> arm table point), the file the MCP
server and UI use. Two samples give a fit with no check; three or more give residuals.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import yaml

from kiara.camera.client import CameraClient
from kiara.config.settings import CALIB_DIR
from kiara.markers.table_tags import TablePlane, _rigid, detect, fit_plane

HEIGHTS = np.round(np.arange(0.0, 0.0501, 0.0025), 4)  # candidate object-centroid heights (m)
AGREE_MM = 12.0
TAGS_FILE = CALIB_DIR / "table_tags.yaml"
H_FILE = CALIB_DIR / "world_table_homography.yaml"


def samples_from_runs(runs: list[Path]) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    px, xy = [], []
    for run in runs:
        for line in (run / "samples.jsonl").read_text().splitlines():
            s = json.loads(line)
            if s.get("object_px"):  # only samples whose object pixel was chosen during the run
                p = s["measured_pose"]["position"]
                px.append(tuple(s["object_px"]))
                xy.append((p["x"], p["y"]))
    return px, xy


def register(plane: TablePlane, px: list, xy: list) -> dict:
    """Best rotation/offset plane -> arm and object height. Residuals are meaningful from 3 samples on."""
    if len(px) < 2:
        raise ValueError("need at least two arm-placed samples")
    arm = np.array(xy, float)
    best = None
    for h in HEIGHTS:
        q = np.array([plane.to_plane_at_height(u, v, h) for u, v in px])
        R, t = _rigid(q, arm)
        res = np.linalg.norm((R @ q.T).T + t - arm, axis=1) * 1000
        # with two samples every height fits exactly; then prefer the one whose spacing matches best
        score = res.mean() if len(px) > 2 else abs(np.linalg.norm(q[0] - q[1]) - np.linalg.norm(arm[0] - arm[1])) * 1000
        if best is None or score < best["score"]:
            best = {"score": float(score), "object_height_m": float(h), "R": R, "t": t, "residual_mm": res}
    return best


def pixel_to_arm_homography(plane: TablePlane, R: np.ndarray, t: np.ndarray) -> np.ndarray:
    A = np.eye(3)
    A[:2, :2], A[:2, 2] = R, t
    return A @ plane.H


def overlay(img: np.ndarray, plane: TablePlane, H: np.ndarray) -> np.ndarray:
    out = img.copy()
    Hi = np.linalg.inv(H)

    def px(x, y):
        u, v = cv2.perspectiveTransform(np.array([[[x, y]]], float), Hi)[0, 0]
        return int(round(u)), int(round(v))

    for x in np.arange(0.0, 0.40, 0.05):
        cv2.line(out, px(x, -0.25), px(x, 0.25), (255, 200, 0), 1)
    for y in np.arange(-0.25, 0.26, 0.05):
        cv2.line(out, px(0.0, y), px(0.35, y), (255, 200, 0), 1)
    cv2.arrowedLine(out, px(0, 0), px(0.1, 0), (0, 0, 255), 2)
    cv2.arrowedLine(out, px(0, 0), px(0, 0.1), (0, 255, 0), 2)
    for i, m in plane.markers.items():
        c = np.array(m["corners_px"], np.int32)
        cv2.polylines(out, [c], True, (0, 0, 255), 1)
        cv2.putText(out, str(i), tuple(c[0]), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 0, 255), 1)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", type=Path, help="arm_camcal run folders with object_px samples")
    ap.add_argument("--image", type=Path, help="world image with the markers (default: grab one now)")
    args = ap.parse_args()

    img = cv2.imread(str(args.image)) if args.image else CameraClient().grab("world")
    size = (img.shape[1], img.shape[0])
    dets = detect(img)
    print(f"markers seen: {sorted(dets)}")
    plane = fit_plane(dets, size)
    cam = plane.camera
    print(f"marker plane: corner rms {plane.corner_rms_mm:.1f} mm; camera f {cam.get('f_px', 0):.0f} px, "
          f"{cam.get('height_m', 0) * 100:.0f} cm above the table, tilted {cam.get('tilt_below_horizon_deg', 0):.0f} deg")

    px, xy = samples_from_runs(args.runs)
    reg = register(plane, px, xy)
    R, t = reg["R"], reg["t"]
    H = pixel_to_arm_homography(plane, R, t)
    tags_arm = {i: [round(float(v), 4) for v in R @ np.array(m["center"]) + t] for i, m in plane.markers.items()}
    cam_arm = (R @ np.array(cam["centre_m"][:2]) + t).tolist() + [cam["centre_m"][2]] if cam else None
    worst = float(reg["residual_mm"].max())
    print(f"{len(px)} samples; object height {reg['object_height_m'] * 100:.1f} cm; residuals (mm): "
          f"{np.round(reg['residual_mm'], 1).tolist()}")
    for i, c in tags_arm.items():
        print(f"  marker {i}: arm x {c[0]:.3f}  y {c[1]:+.3f}")
    print(f"  camera: arm x {cam_arm[0]:.3f}  y {cam_arm[1]:+.3f}  z {cam_arm[2]:.3f}" if cam_arm else "")

    CALIB_DIR.mkdir(exist_ok=True)
    TAGS_FILE.write_text(yaml.safe_dump({
        "description": "ArUco DICT_4X4_50 80 mm markers on the table; plane frame = marker "
                       f"{plane.ref} centre; registration plane -> arm from arm-placed samples",
        "image_size": list(size), "corner_rms_mm": plane.corner_rms_mm,
        "markers_plane": {i: {"center": m["center"], "angle_deg": m["angle_deg"]} for i, m in plane.markers.items()},
        "markers_arm_xy": tags_arm,
        "camera_estimate": {k: cam[k] for k in ("f_px", "K", "R", "t", "height_m", "tilt_below_horizon_deg")} | {
            "centre_arm_m": cam_arm, "note": "principal point at image centre, no distortion; plane frame"},
        "registration": {"R_plane_to_arm": R.tolist(), "t_plane_to_arm": t.tolist(), "n_samples": len(px),
                         "object_height_m": reg["object_height_m"], "residual_mm": reg["residual_mm"].tolist(),
                         "source_runs": [str(r) for r in args.runs]},
    }, sort_keys=False))
    out_png = CALIB_DIR.parent / "docs" / "img" / "table_tags_overlay.png"
    out_png.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_png), cv2.resize(overlay(img, plane, H), None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST))
    print(f"wrote {TAGS_FILE} and {out_png}")

    if len(px) >= 3 and worst <= AGREE_MM:
        if H_FILE.exists():
            H_FILE.with_name("world_table_homography.before.yaml").write_text(H_FILE.read_text())
        H_FILE.write_text(yaml.safe_dump({
            "description": "pixel (u, v) -> arm table point (x, y) [m], world camera, table level (z = 0); "
                           "from the marker plane + arm registration", "camera": "world", "image_size": list(size),
            "H_pixel_to_table": H.tolist(), "n_points": len(px), "residual_mm_mean": float(reg["residual_mm"].mean()),
            "residual_mm_max": worst, "leave_one_out_mm_mean": None, "source": str(TAGS_FILE)}, sort_keys=False))
        print(f"installed {H_FILE}")
    else:
        print(f"not installed as {H_FILE.name}: needs >= 3 samples within {AGREE_MM:.0f} mm "
              f"(have {len(px)}, worst {worst:.1f} mm)")


if __name__ == "__main__":
    main()
