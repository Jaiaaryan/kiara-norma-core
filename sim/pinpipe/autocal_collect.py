"""Collect camera measurements of the tip for one arm (other arm parked at home):

    python autocal_collect.py links  [--height 0] [--out output/autocal_links]

Per point and needle orientation: hover, straight line down to the commanded height, read the
encoders, take a full-resolution photo. Writes samples.json plus crop sheets (zoomed, with a
pixel grid) on which the tip is read by eye; autocal_fit.py then refits the calibration.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

import autocal as ac
import pipeline
from calibrate_robot import table_to_robot

POINTS = [(37.5, 37.5), (37.5, 87.5), (87.5, 12.5), (87.5, 62.5), (87.5, 112.5),
          (137.5, 37.5), (137.5, 87.5), (112.5, 87.5)]
ORIENTATIONS = [(35.0, 40.0), (35.0, -40.0), (22.0, 0.0)]   # tilt, azimuth offset (deg)
HALF, ZOOM = 75, 4


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("robot")
    ap.add_argument("--height", type=float, default=0.0, help="commanded tip height (model mm)")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--points", type=str, default=None, help="x,y;x,y;... instead of the default grid")
    ap.add_argument("--orient", type=str, default=None, help="tilt,az;tilt,az;...")
    args = ap.parse_args()
    out = args.out or Path(__file__).parent / "output" / f"autocal_{args.robot}"
    out.mkdir(parents=True, exist_ok=True)
    points = POINTS if not args.points else [tuple(float(v) for v in p.split(",")) for p in args.points.split(";")]
    orients = ORIENTATIONS if not args.orient else [tuple(float(v) for v in p.split(",")) for p in args.orient.split(";")]

    pipe = pipeline.PinPipeline(["links", "rechts"])
    pipe.connect()
    arm = pipe.arms[args.robot]
    samples, crops = [], []
    try:
        for tilt, az in orients:
            for x, y in points:
                tag = f"{args.robot} ({x:.1f},{y:.1f}) tilt {tilt:.0f} az {az:.0f}"
                try:
                    _, direction = ac.goto(pipe, args.robot, x, y, args.height + 30.0, tilt, az)
                    target = table_to_robot(arm.cal, x, y, args.height)
                    way = arm.model.line(arm.angles(), target)
                    if not arm.bus.stream_joints(way):
                        raise pipeline.PipelineError("descent blocked")
                    time.sleep(0.8)
                    q = np.mean([arm.angles() for _ in range(5)], axis=0)
                    image = ac.photo()
                    q2 = np.mean([arm.angles() for _ in range(5)], axis=0)
                    px, H, ids = ac.tip_pixel(image, pipe.table, (x, y))
                    k = len(samples)
                    crop, origin = ac.crop_with_grid(image, px, half=HALF, zoom=ZOOM)
                    cv2.putText(crop, f"#{k}", (8, crop.shape[0] - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
                    crops.append(crop)
                    cv2.imwrite(str(out / f"photo_{k:02d}.jpg"), image)
                    samples.append({"k": k, "arm": args.robot, "target_mm": [x, y], "height_cmd": args.height,
                                    "tilt": tilt, "az": az, "angles": ((q + q2) / 2).tolist(),
                                    "moved_deg": float(np.degrees(np.abs(q2 - q).max())),
                                    "crop_origin": list(origin), "pred_px": px.tolist(),
                                    "H": H.tolist(), "markers": ids, "image_size": list(image.shape[:2])})
                    print(tag, "ok", flush=True)
                    arm.bus.stream_joints(arm.model.line(arm.angles(), table_to_robot(arm.cal, x, y, args.height + 30.0)))
                except (pipeline.PipelineError, ValueError, RuntimeError, OSError) as e:
                    print(tag, "SKIPPED:", e, flush=True)
                    if arm.bus.overloaded():
                        print("  overload cleared:", arm.bus.clear_overload())
                    try:
                        s = ac.tip_state(arm)
                        if s["h"] < 25:
                            arm.bus.stream_joints(arm.model.line(arm.angles(), table_to_robot(arm.cal, *s["xy"], 40.0)))
                    except Exception as e2:  # noqa: BLE001
                        print("  lift failed:", e2)
    finally:
        (out / "samples.json").write_text(json.dumps(samples, indent=1))
        for i in range(0, len(crops), 4):
            group = crops[i:i + 4] + [np.zeros_like(crops[0])] * (4 - len(crops[i:i + 4]))
            sheet = np.vstack([np.hstack(group[:2]), np.hstack(group[2:])])
            cv2.imwrite(str(out / f"sheet_{i // 4:02d}.jpg"), sheet)
        try:
            pipe.move_to_angles(args.robot, [0.0, -1.22, -0.373, 1.404, -0.005, -0.3, 0.05], lift_first=True)
        except Exception as e:  # noqa: BLE001
            print("park failed:", e)
        pipe.close()
    print(len(samples), "samples in", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
