"""Fit a pixel <-> table-plane homography for the world camera from arm_camcal samples.

    uv run python -m kiara.arm_camcal.fit data/arm_camcal/<run>

Writes calibration/world_table_homography.yaml and <run>/overlay.png (a 5 cm grid drawn back onto the
image). The mapping holds for points at the object's centroid height; it is the bridge until the
chessboard + ArUco calibration (docs/PLAN.md phases 2-3) gives full intrinsics and extrinsics.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import yaml

from kiara.config.settings import CALIB_DIR
from kiara.detection.color_objects import find_color_blobs

STATIC_PX = 4.0  # a blob seen at the same pixel in most samples is scenery, not the object


def load(run: Path) -> list[dict]:
    return [json.loads(line) for line in (run / "samples.jsonl").read_text().splitlines() if line.strip()]


def static_points(samples: list[dict]) -> list[tuple[float, float]]:
    """Blob positions that recur in more than half of the samples (the object moves every sample)."""
    pts = [(b["u"], b["v"]) for s in samples for b in s["blobs"]]
    out: list[tuple[float, float]] = []
    for p in pts:
        hits = sum(any(np.hypot(b["u"] - p[0], b["v"] - p[1]) < STATIC_PX for b in s["blobs"]) for s in samples)
        if hits > len(samples) / 2 and not any(np.hypot(p[0] - q[0], p[1] - q[1]) < STATIC_PX for q in out):
            out.append(p)
    return out


def object_pixel(sample: dict, static: list[tuple[float, float]]) -> tuple[float, float] | None:
    moving = [b for b in sample["blobs"]
              if not any(np.hypot(b["u"] - s[0], b["v"] - s[1]) < STATIC_PX for s in static)]
    if not moving:
        return None
    b = max(moving, key=lambda b: b["area"])
    return b["u"], b["v"]


def pairs(samples: list[dict]) -> tuple[np.ndarray, np.ndarray, list[int]]:
    static = static_points(samples)
    px, xy, idx = [], [], []
    for s in samples:
        p = object_pixel(s, static)
        if p is None:
            continue
        pos = s["measured_pose"]["position"]
        px.append(p)
        xy.append((pos["x"], pos["y"]))
        idx.append(s["index"])
    return np.array(px, float), np.array(xy, float), idx


def fit_homography(px: np.ndarray, xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """H maps pixel -> table (x, y). Returns (H, inlier mask)."""
    H, mask = cv2.findHomography(px, xy, cv2.RANSAC, ransacReprojThreshold=0.015)
    if H is None:
        raise ValueError("homography fit failed (need >= 4 well-spread points)")
    return H, mask.ravel().astype(bool)


def apply(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    return cv2.perspectiveTransform(np.asarray(pts, float).reshape(-1, 1, 2), H).reshape(-1, 2)


def leave_one_out_mm(px: np.ndarray, xy: np.ndarray) -> list[float]:
    errs = []
    for i in range(len(px)):
        keep = np.arange(len(px)) != i
        H, _ = cv2.findHomography(px[keep], xy[keep], 0)
        errs.append(float(np.linalg.norm(apply(H, px[i:i + 1])[0] - xy[i]) * 1000))
    return errs


def overlay(img: np.ndarray, H: np.ndarray, step: float = 0.05) -> np.ndarray:
    """Draw a table grid (every `step` m) and the arm's X/Y axes using the inverse mapping."""
    Hi = np.linalg.inv(H)
    out = img.copy()
    xs, ys = np.arange(0.0, 0.30 + 1e-9, step), np.arange(-0.20, 0.20 + 1e-9, step)
    for x in xs:
        line = apply(Hi, np.array([[x, ys[0]], [x, ys[-1]]]))
        cv2.line(out, tuple(np.int32(line[0])), tuple(np.int32(line[1])), (255, 200, 0), 1)
    for y in ys:
        line = apply(Hi, np.array([[xs[0], y], [xs[-1], y]]))
        cv2.line(out, tuple(np.int32(line[0])), tuple(np.int32(line[1])), (255, 200, 0), 1)
    o, ax, ay = apply(Hi, np.array([[0, 0], [0.1, 0], [0, 0.1]]))
    cv2.arrowedLine(out, tuple(np.int32(o)), tuple(np.int32(ax)), (0, 0, 255), 2)  # +X red
    cv2.arrowedLine(out, tuple(np.int32(o)), tuple(np.int32(ay)), (0, 255, 0), 2)  # +Y green
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", type=Path)
    ap.add_argument("--color", help="re-detect this colour in the saved world images (e.g. green)")
    args = ap.parse_args()
    samples = load(args.run)
    if args.color:
        for s in samples:
            img = cv2.imread(str(args.run / s["image"]))
            s["blobs"] = [b.as_dict() for b in find_color_blobs(img, args.color, table_only=True)]
    px, xy, idx = pairs(samples)
    print(f"{len(samples)} samples, {len(px)} with an object pixel")
    H, inliers = fit_homography(px, xy)
    loo = leave_one_out_mm(px[inliers], xy[inliers]) if inliers.sum() >= 5 else []
    resid = np.linalg.norm(apply(H, px) - xy, axis=1) * 1000
    for i, r, ok in zip(idx, resid, inliers):
        print(f"  sample {i:2d}: residual {r:5.1f} mm{'' if ok else '  (outlier)'}")
    if loo:
        print(f"leave-one-out error: mean {np.mean(loo):.1f} mm, max {np.max(loo):.1f} mm")
    size = samples[0]["image_size"]
    out = {
        "description": "pixel (u, v) -> arm table point (x, y) [m], world camera, object-centroid height",
        "camera": "world", "image_size": size, "H_pixel_to_table": H.tolist(),
        "n_points": int(inliers.sum()), "residual_mm_mean": float(resid[inliers].mean()),
        "leave_one_out_mm_mean": float(np.mean(loo)) if loo else None,
        "source_run": str(args.run),
    }
    CALIB_DIR.mkdir(exist_ok=True)
    (CALIB_DIR / "world_table_homography.yaml").write_text(yaml.safe_dump(out, sort_keys=False))
    img = cv2.imread(str(args.run / samples[-1]["image"]))
    ov = overlay(img, H)
    for (u, v), ok in zip(px, inliers):
        cv2.circle(ov, (int(u), int(v)), 3, (0, 255, 0) if ok else (0, 0, 255), -1)
    cv2.imwrite(str(args.run / "overlay.png"), ov)
    print(f"wrote {CALIB_DIR / 'world_table_homography.yaml'} and {args.run / 'overlay.png'}")


if __name__ == "__main__":
    main()
