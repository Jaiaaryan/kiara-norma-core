"""Refit an arm's table_to_robot calibration from camera measurements of the tip
(autocal_collect.py + labels.json with the tip pixel read off the crop sheets).

    python autocal_fit.py links [--dirs output/autocal_links ...] [--joints 2,4,6] [--write]

Fits the base pose in the table plane (theta, x, y), the tool tip offset and, on request,
zero offsets of single joints. The table height/tilt (z) is not touched: the top camera
cannot see it. Prints the error before/after and a leave-one-out check.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

import robots
from calibrate_robot import arm_model, load_table_to_robot, robot_to_table
from calibrate_table import camera_nadir_mm, to_mm
from camera import CAMERA_HEIGHT_MM


def load_samples(dirs, height_real):
    out = []
    for d in dirs:
        d = Path(d)
        samples = json.loads((d / "samples.json").read_text())
        labels = json.loads((d / "labels.json").read_text())
        for s in samples:
            if str(s["k"]) not in labels:
                continue
            px = np.array(s["crop_origin"], dtype=float) + np.array(labels[str(s["k"])], dtype=float)
            H = np.array(s["H"])
            plane = to_mm(H, [px])[0]
            nadir = camera_nadir_mm(H, (*s["image_size"], 3), CAMERA_HEIGHT_MM)
            xy = nadir + (plane - nadir) * (1.0 - height_real / CAMERA_HEIGHT_MM)
            out.append({"q": np.array(s["angles"]), "xy": xy, "target": np.array(s["target_mm"]),
                        "tilt": s["tilt"], "az": s["az"], "k": s["k"], "dir": d.name})
    return out


def predict(model, theta, bxy, tool, dq, q):
    R, p = model.flange_pose(q + dq)
    tip = p + R @ tool
    c, s = math.cos(theta), math.sin(theta)
    dx, dy = tip[0] - bxy[0], tip[1] - bxy[1]
    return np.array([c * dx + s * dy, -s * dx + c * dy]) * 1000.0


def touch_residuals(model, cal, theta, bxy, tool, dq, plane):
    """Hand touches of known table points (calibrate_robot.py): tip vs table point, 3D, in mm."""
    out = []
    c, s = math.cos(theta), math.sin(theta)
    for t in cal.get("_touches", []):
        R, p = model.flange_pose(np.array(t["angles"]) + dq)
        tip = p + R @ tool
        x, y = t["table_mm"][0] / 1000.0, t["table_mm"][1] / 1000.0
        out.append([tip[0] - (c * x - s * y + bxy[0]), tip[1] - (s * x + c * y + bxy[1]),
                    tip[2] - (plane[0] + plane[1] * x + plane[2] * y)])
    return np.array(out).reshape(-1, 3) * 1000.0


def fit(model, cal, samples, joints, prior_deg=1.5, tool_prior_mm=None, touch_weight=0.0):
    x0 = np.concatenate([[cal["theta"]], cal["translation"][:2], cal["tool_offset"], np.zeros(len(joints))])
    if touch_weight:
        return fit_with_touches(model, cal, samples, joints, prior_deg, touch_weight)

    def unpack(x):
        dq = np.zeros(7)
        for j, v in zip(joints, x[6:]):
            dq[j - 1] = v
        return x[0], x[1:3], x[3:6], dq

    def residuals(x):
        theta, bxy, tool, dq = unpack(x)
        r = [predict(model, theta, bxy, tool, dq, s["q"]) - s["xy"] for s in samples]
        extra = [x[6:] / math.radians(prior_deg)]          # weak pull of the joint offsets to zero (1 = 1 mm)
        if tool_prior_mm:
            extra.append((x[3:6] - x0[3:6]) * 1000.0 / tool_prior_mm)
        return np.concatenate([np.concatenate(r), *extra])

    sol = least_squares(residuals, x0)
    return unpack(sol.x)


def fit_with_touches(model, cal, samples, joints, prior_deg, touch_weight):
    """Camera measurements (xy) and hand touches (xyz) together; also refits the table plane."""
    n = len(joints)
    x0 = np.concatenate([[cal["theta"]], cal["translation"][:2], cal["tool_offset"], np.zeros(n),
                         [cal["translation"][2]], cal["tilt"]])

    def unpack(x):
        dq = np.zeros(7)
        for j, v in zip(joints, x[6:6 + n]):
            dq[j - 1] = v
        return x[0], x[1:3], x[3:6], dq, x[6 + n:9 + n]

    def residuals(x):
        theta, bxy, tool, dq, plane = unpack(x)
        r = [predict(model, theta, bxy, tool, dq, s["q"]) - s["xy"] for s in samples]
        return np.concatenate([np.concatenate(r), x[6:6 + n] / math.radians(prior_deg),
                               touch_residuals(model, cal, theta, bxy, tool, dq, plane).ravel() * touch_weight])

    sol = least_squares(residuals, x0)
    theta, bxy, tool, dq, plane = unpack(sol.x)
    cal["_plane"] = plane
    cal["_touch_err"] = touch_residuals(model, cal, theta, bxy, tool, dq, plane)
    return theta, bxy, tool, dq


def errors(model, params, samples):
    return np.array([np.linalg.norm(predict(model, *params, s["q"]) - s["xy"]) for s in samples])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("robot")
    ap.add_argument("--dirs", nargs="*", default=None)
    ap.add_argument("--joints", default="", help="motors whose zero offset is fitted, e.g. 2,4,6")
    ap.add_argument("--height", type=float, default=3.0, help="real tip height above the table in the photos (mm)")
    ap.add_argument("--tool-prior", type=float, default=0.0, help="keep the tool offset near the old one (mm, 0 = free)")
    ap.add_argument("--touch-weight", type=float, default=0.0,
                    help="also use the hand touches stored in the calibration file (0.3 = a touch counts 1/3 of a photo)")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    path = robots.file_for(args.robot, "table_to_robot")
    cal = load_table_to_robot(path)
    cal["_touches"] = cal["touches"]
    model = arm_model(cal, robots.joint_limits(args.robot))
    samples = load_samples(args.dirs or [Path(__file__).parent / "output" / f"autocal_{args.robot}"], args.height)
    joints = [int(v) for v in args.joints.split(",") if v]
    old = (cal["theta"], cal["translation"][:2], cal["tool_offset"], np.array(cal.get("joint_offsets", [0.0] * 7)))
    e0 = errors(model, old, samples)
    print(f"{len(samples)} measurements. Before: mean {e0.mean():.1f} mm, max {e0.max():.1f} mm")
    for s in samples:
        d = predict(model, *old, s["q"]) - s["xy"]
        print(f"   #{s['k']:2d} {s['dir'][-12:]:>12} target {s['target']} tilt {s['tilt']:.0f} az {s['az']:4.0f}: "
              f"model-camera = ({d[0]:5.1f}, {d[1]:5.1f}) mm")
    new = fit(model, cal, samples, joints, tool_prior_mm=args.tool_prior, touch_weight=args.touch_weight)
    e1 = errors(model, new, samples)
    loo = []
    for i in range(len(samples)):
        rest = samples[:i] + samples[i + 1:]
        loo.append(errors(model, fit(model, cal, rest, joints, tool_prior_mm=args.tool_prior, touch_weight=args.touch_weight), [samples[i]])[0])
    loo = np.array(loo)
    print(f"After:  mean {e1.mean():.1f} mm, max {e1.max():.1f} mm; leave-one-out mean {loo.mean():.1f}, max {loo.max():.1f} mm")
    theta, bxy, tool, dq = new
    if args.touch_weight:
        te = cal["_touch_err"]
        print(f"hand touches: xy error mean {np.linalg.norm(te[:, :2], axis=1).mean():.1f} mm, z error mean "
              f"{np.abs(te[:, 2]).mean():.1f} mm (max {np.abs(te[:, 2]).max():.1f}); table z at origin "
              f"{cal['translation'][2] * 1000:.1f} -> {cal['_plane'][0] * 1000:.1f} mm, tilt "
              f"{np.round(np.degrees(np.arctan(cal['tilt'])), 2)} -> {np.round(np.degrees(np.arctan(cal['_plane'][1:])), 2)} deg")
    print(f"theta {cal['theta']:.4f} -> {theta:.4f}; base xy {np.round(cal['translation'][:2] * 1000, 1)} -> "
          f"{np.round(bxy * 1000, 1)} mm; tool {np.round(cal['tool_offset'] * 1000, 1)} -> {np.round(tool * 1000, 1)} mm; "
          f"joint offsets deg {np.round(np.degrees(dq), 2).tolist()}")
    if args.write:
        raw = json.loads(path.read_text(encoding="utf-8"))
        backup = path.with_suffix(".before_autocal.json")
        if not backup.exists():
            backup.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        raw["theta"] = float(theta)
        raw["translation"] = [float(bxy[0]), float(bxy[1]), raw["translation"][2]]
        raw["tool_offset"] = [float(v) for v in tool]
        raw["joint_offsets"] = [float(v) for v in dq]
        if args.touch_weight:
            raw["translation"][2] = float(cal["_plane"][0])
            raw["tilt"] = [float(v) for v in cal["_plane"][1:]]
        raw["autocal"] = {"measurements": len(samples), "mean_mm": round(float(e1.mean()), 2),
                          "max_mm": round(float(e1.max()), 2), "loo_mean_mm": round(float(loo.mean()), 2)}
        path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        print("written:", path.name, "(old file kept as", backup.name + ")")
    return 0


if __name__ == "__main__":
    sys.exit(main())
