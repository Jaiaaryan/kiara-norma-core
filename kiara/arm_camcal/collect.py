"""Self-calibrate the world camera against the arm with one small object (no printed targets).

The arm puts the object down on a grid of known table points, parks out of view, the world camera
photographs it, and the arm picks it up again where it let go. Only the arm's own positions steer it:
the camera only watches, so a wrong map cannot make it miss. Each sample stores the commanded target, the arm's measured pose and
motor steps at release, every dark blob found, and the world + wrist images. fit.py turns the samples
into a pixel <-> table mapping.

    uv run python -m kiara.arm_camcal.collect --handover --color green   # recommended: you put a flat block
                                                                          # between the open jaws at (0.17, 0)
    uv run python -m kiara.arm_camcal.collect --teach            # you place the open gripper around the object
    uv run python -m kiara.arm_camcal.collect --start 0.18 0.0   # object already at a known point
    uv run python -m kiara.arm_camcal.collect --find green       # wrist camera finds and centres on it
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2

from kiara.arm.client import ArmClient, ArmError
from kiara.camera.client import CameraClient
from kiara.config.settings import DATA_DIR, READY, TABLE_X, TABLE_Y, Pose
from kiara.detection.color_objects import find_color_blobs
from kiara.detection.dark_objects import draw, find_dark_blobs
from kiara.arm_camcal import track
from kiara.arm_camcal.fit import fit_run
from kiara.manipulation.pick_place import (GRIP_Z, StepLog, _vertical, approach_z, go_park, go_ready, grasp, pick,
                                           place, solve_all, travel)
from kiara.visual_servo.wrist_center import ServoLog, center_over, search

SETTLE_S = 1.5


def default_grid() -> list[tuple[float, float]]:
    """4 x 5 table points across the reachable board, snake order (short moves between neighbours)."""
    xs = [0.12, 0.155, 0.19, 0.225]
    ys = [-0.12, -0.06, 0.0, 0.06, 0.12]
    pts = [(x, y) for i, x in enumerate(xs) for y in (ys if i % 2 == 0 else ys[::-1])]
    assert all(TABLE_X[0] <= x <= TABLE_X[1] and TABLE_Y[0] <= y <= TABLE_Y[1] for x, y in pts)
    return pts


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def teach(arm: ArmClient) -> tuple[float, float]:
    input("Hold the arm. Press Enter to release torque (the arm goes limp)...")
    arm.gripper(1.0)
    arm.torque(False)
    input("Put the open jaws around the object, gripper vertical, tips near the table. Press Enter...")
    xs, ys = [], []
    for _ in range(5):
        p = arm.state()["pose"]["position"]
        xs.append(p["x"])
        ys.append(p["y"])
        time.sleep(0.1)
    x, y = sum(xs) / len(xs), sum(ys) / len(ys)
    input(f"Object read at x={x:.3f} y={y:.3f}. Keep holding the arm; press Enter and it powers up "
          "and lifts to the approach height...")
    return x, y


HANDOVER_XY = (0.17, 0.0)


def handover(arm: ArmClient, x: float, y: float) -> float | None:
    """Lower the open jaws to grip height at (x, y), wait for a person to put the block between the fingertips,
    close on it and lift. Returns the grip opening, or None if nothing was gripped."""
    log = StepLog()
    above = Pose(x, y, approach_z(arm, x, y))
    solve_all(arm, [above, Pose(x, y, GRIP_Z)])
    arm.gripper(1.0)
    travel(arm, above, log, "to_handover")
    _vertical(arm, x, y, above.z, GRIP_Z, 0.0, log, "down_handover")
    input(f"Jaws are open at ({x:.2f}, {y:.2f}). Stand the flat block on the table between the fingertips, "
          "hand clear. Press Enter to close...")
    held, grip = grasp(arm, log)
    if held:
        _vertical(arm, x, y, GRIP_Z, above.z, 0.0, log, "lift_handover")
    return grip if held else None


def snapshot(cam: CameraClient, run: Path, idx: int, detect) -> dict:
    world = cam.grab("world", settle_s=SETTLE_S)
    wrist = cam.grab("wrist")
    blobs = detect(world)
    cv2.imwrite(str(run / f"{idx:02d}_world.jpg"), world)
    cv2.imwrite(str(run / f"{idx:02d}_wrist.jpg"), wrist)
    cv2.imwrite(str(run / f"{idx:02d}_world_det.png"), draw(world, blobs))
    return {"image": f"{idx:02d}_world.jpg", "image_size": [world.shape[1], world.shape[0]],
            "blobs": [b.as_dict() for b in blobs]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--handover", action="store_true", help=f"hand the block to the open jaws at {HANDOVER_XY}")
    src.add_argument("--teach", action="store_true", help="hand-guide the open gripper around the object")
    src.add_argument("--start", nargs=2, type=float, metavar=("X", "Y"), help="object's current table point")
    src.add_argument("--find", metavar="COLOR", help="find the object of this colour with the wrist camera")
    ap.add_argument("--limit", type=int, default=0, help="only the first N grid points")
    ap.add_argument("--color", help="object colour for detection (default: dark object); --find sets it")
    args = ap.parse_args()

    arm, cam = ArmClient(), CameraClient()
    run = DATA_DIR / "arm_camcal" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run.mkdir(parents=True)
    samples = (run / "samples.jsonl").open("a")
    print(f"run folder: {run}")

    color = args.find or args.color
    detect = (lambda img: find_color_blobs(img, color)) if color else find_dark_blobs
    detect_world = (lambda img: find_color_blobs(img, color, table_only=True)) if color else find_dark_blobs
    if args.find:
        servo = ServoLog()
        cur = center_over(arm, cam, detect, *search(arm, cam, detect), log=servo)
        (run / "servo.json").write_text(json.dumps(servo.rows, indent=1))
        print(f"wrist camera centred on the {color} object at ({cur[0]:.3f}, {cur[1]:.3f})")
    elif args.handover:
        cur = HANDOVER_XY
    else:
        cur = teach(arm) if args.teach else tuple(args.start)
    holding_grip = None
    if args.handover:
        holding_grip = handover(arm, *cur)
        if holding_grip is None:
            print("nothing between the jaws; run again")
            arm.gripper(1.0)
            return
    grid = []
    for gx, gy in default_grid():
        try:
            approach_z(arm, gx, gy)
            grid.append((gx, gy))
        except ArmError:
            print(f"skipping unreachable grid point ({gx:.3f}, {gy:.3f})")
    grid = grid[: args.limit or None]
    seen_px: list[tuple[float, float]] = []
    seen_xy: list[tuple[float, float]] = []
    try:
        for i, (tx, ty) in enumerate(grid):
            t0 = time.time()
            print(f"[{i + 1}/{len(grid)}] pick at ({cur[0]:.3f}, {cur[1]:.3f}) -> place at ({tx:.3f}, {ty:.3f})")
            if holding_grip is not None:  # already holding it (hand-over)
                picked, holding_grip = {"gripped": True, "grip": holding_grip, "log": []}, None
            else:
                picked = pick(arm, *cur)
            if not picked["gripped"] and color:  # missed: find it with the wrist camera and try once more
                print("  missed; re-centring with the wrist camera")
                arm.gripper(1.0)
                cur = center_over(arm, cam, detect, *cur, heights=(0.05,))
                picked = pick(arm, *cur)
            if not picked["gripped"]:
                print("  close did not stall: nothing gripped. Stopping; check the object position.")
                break
            placed = place(arm, tx, ty, grip=picked["grip"])
            # arm is now right above the object it just put down: where it appears in the wrist camera
            wrist_blobs = detect(cam.grab("wrist", settle_s=0.8))
            go_park(arm)
            snap = snapshot(cam, run, i, detect_world)
            st = placed["state_at_place"]
            mx, my = st["pose"]["position"]["x"], st["pose"]["position"]["y"]
            predicted = track.predict_pixel(seen_px, seen_xy, mx, my)
            chosen = track.select(snap["blobs"], predicted, snap["image_size"][0])
            if chosen:
                seen_px.append((chosen["u"], chosen["v"]))
                seen_xy.append((mx, my))
            row = {
                "t": now(), "index": i,
                "picked_from": {"x": cur[0], "y": cur[1]}, "grip_opening": picked["grip"],
                "target": {"x": tx, "y": ty},
                "measured_pose": st["pose"],
                "motor_steps": [j["steps"] for j in st["joints"]],
                "joint_angles_rad": [j["angle_rad"] for j in st["joints"]],
                **snap,
                "predicted_px": predicted, "object_px": [chosen["u"], chosen["v"]] if chosen else None,
                "wrist_px_when_above": ([wrist_blobs[0].u, wrist_blobs[0].v] if wrist_blobs else None),
                "duration_s": round(time.time() - t0, 1),
                "log": picked["log"] + placed["log"],
            }
            samples.write(json.dumps(row) + "\n")
            samples.flush()
            print(f"  blobs: {[(round(b['u'], 1), round(b['v'], 1)) for b in snap['blobs']]} -> object "
                  f"{None if not chosen else (round(chosen['u'], 1), round(chosen['v'], 1))}"
                  f"{'' if predicted is None else f' (predicted {predicted[0]:.0f}, {predicted[1]:.0f})'}")
            cur = (tx, ty)
    except ArmError as e:
        print(f"stopped: {e}")
    finally:
        samples.close()
        try:
            go_ready(arm)
        except ArmError as e:
            print(f"could not return to ready: {e}")
        print(f"object left at ({cur[0]:.3f}, {cur[1]:.3f}). samples: {run / 'samples.jsonl'}")
        if len(seen_px) >= 4:
            fit_run(run)


if __name__ == "__main__":
    main()
