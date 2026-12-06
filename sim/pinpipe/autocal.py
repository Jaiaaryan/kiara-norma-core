"""Self-calibration helpers: drive the tip to table points with a tilted needle (so the top
camera sees the tip), find table contact from the servo load, photograph, and record
(table point, joint angles). Used by the autocal_*.py scripts; hackathon tooling.

Table frame = calibrate_table.py (mm). Needle direction is given as tilt from vertical plus
an azimuth offset relative to "away from the arm base" (so the body never hides the tip).
"""

import math
import struct
import time

import cv2
import numpy as np

import pipeline
from calibrate_robot import height_above_table, robot_to_table, table_to_robot
from calibrate_table import table_homography, to_mm
from camera import PHOTO_SOURCE, FrameSource

ADDR_LOAD = 60
PITCH_MOTORS = (2, 3, 4, 6)


def photo(source: str = PHOTO_SOURCE) -> np.ndarray:
    for attempt in range(3):
        try:
            src = FrameSource(source)
            image = src.read()
            src.close()
            return image
        except (RuntimeError, OSError):
            if attempt == 2:
                raise
            time.sleep(1.0)


def loads(arm) -> np.ndarray:
    """Signed present load of motors 1..7 (0.1 % of stall torque)."""
    bus = arm.bus._connection()
    out = []
    for motor in arm.bus.MOTOR_IDS:
        (word,) = struct.unpack("<H", bus.read(motor, ADDR_LOAD, 2))
        out.append(-(word & 0x3FF) if word & 0x400 else word & 0x3FF)
    return np.array(out, dtype=float)


def mean_loads(arm, n: int = 5) -> np.ndarray:
    return np.mean([loads(arm) for _ in range(n)], axis=0)


def base_table(arm) -> np.ndarray:
    return robot_to_table(arm.cal, 0.0, 0.0)


def needle_direction(arm, x_mm, y_mm, tilt_deg: float, az_deg: float = 0.0) -> np.ndarray:
    """Needle direction in robot coordinates: tilted by tilt_deg, tip leaning away from the
    arm base (az_deg turns that lean about the vertical)."""
    out = np.array([x_mm, y_mm]) - base_table(arm)
    a = math.atan2(out[1], out[0]) + math.radians(az_deg)
    t = math.radians(tilt_deg)
    dx, dy = math.sin(t) * math.cos(a), math.sin(t) * math.sin(a)
    c, s = math.cos(arm.cal["theta"]), math.sin(arm.cal["theta"])
    return np.array([c * dx - s * dy, s * dx + c * dy, -math.cos(t)])


def tip_state(arm, q=None) -> dict:
    q = arm.angles() if q is None else q
    tip, axis = arm.model.fk(q)
    xy = robot_to_table(arm.cal, tip[0], tip[1])
    return {"xy": xy, "h": height_above_table(arm.cal, tip), "axis": axis}


def goto(pipe, name, x_mm, y_mm, h_mm, tilt_deg=30.0, az_deg=0.0, speed=None, seed=None):
    """Joint move (lifting first when low) to the tip pose; returns the IK result."""
    arm = pipe.arms[name]
    direction = needle_direction(arm, x_mm, y_mm, tilt_deg, az_deg)
    target = table_to_robot(arm.cal, x_mm, y_mm, h_mm)
    result = arm.model.ik(target, direction=direction, seed=seed)
    if not result.reachable or result.tilt_deg > 25.0:
        raise pipeline.PipelineError(f"{name}: ({x_mm:.0f},{y_mm:.0f},{h_mm:.0f}) tilt {tilt_deg} az {az_deg} "
                                     f"not reachable (err {result.position_error * 1000:.1f} mm, "
                                     f"off-direction {result.tilt_deg:.1f} deg)")
    pipe.move_to_angles(name, result.angles, speed=speed, lift_first=True, min_height_mm=5.0)
    return result, direction


def descend_to_contact(pipe, name, x_mm, y_mm, direction, h_start, h_end=-12.0, step_mm=1.0,
                       threshold=60.0, speed=0.15, log=None):
    """Lower the tip straight down in small steps until the pitch motors' load changes
    (table contact) or h_end. Returns (contact found, commanded height at the stop)."""
    arm = pipe.arms[name]
    q = arm.angles()
    base = None
    history = []
    h = h_start
    while h > h_end:
        h -= step_mm
        r = arm.model.ik(table_to_robot(arm.cal, x_mm, y_mm, h), direction=direction, seed=q)
        if not r.reachable:
            raise pipeline.PipelineError(f"{name}: descent not reachable at h={h:.1f}")
        arm.bus.move_joints(r.angles, speed=speed)
        q = r.angles
        time.sleep(0.15)
        ld = mean_loads(arm)
        err = np.degrees(arm.angles() - q)
        history.append(ld)
        if log is not None:
            log.append({"h": h, "load": ld.tolist(), "err_deg": err.tolist()})
        if len(history) >= 3 and base is None:
            base = np.mean(history[:3], axis=0)
        if base is not None:
            idx = [m - 1 for m in PITCH_MOTORS]
            # compare with the trend of the previous free steps, not just the start
            ref = np.mean(history[max(0, len(history) - 5):-1], axis=0) if len(history) > 3 else base
            if np.abs(ld[idx] - base[idx]).max() > threshold:
                return True, h
    return False, h


def tip_pixel(image, table, xy_mm):
    H, ids = table_homography(image, table)
    return to_mm(np.linalg.inv(H), [xy_mm])[0], H, ids


def crop_with_grid(image, centre_px, half=110, zoom=5, mark=None):
    """Zoomed crop around centre_px with a labelled pixel grid (for reading a point by eye)."""
    cx, cy = int(round(centre_px[0])), int(round(centre_px[1]))
    x0, y0 = cx - half, cy - half
    pad = cv2.copyMakeBorder(image, half, half, half, half, cv2.BORDER_CONSTANT)
    crop = pad[y0 + half:y0 + 3 * half, x0 + half:x0 + 3 * half]
    big = cv2.resize(crop, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
    for k in range(0, 2 * half + 1, 20):
        p = k * zoom
        cv2.line(big, (p, 0), (p, big.shape[0]), (0, 255, 255), 1)
        cv2.line(big, (0, p), (big.shape[1], p), (0, 255, 255), 1)
        cv2.putText(big, str(k), (p + 2, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)
        cv2.putText(big, str(k), (2, p + 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)
    if mark is not None:
        m = (int((mark[0] - x0) * zoom), int((mark[1] - y0) * zoom))
        cv2.drawMarker(big, m, (0, 0, 255), cv2.MARKER_CROSS, 30, 1)
    return big, (x0, y0)


LIVE_SOURCE = PHOTO_SOURCE.replace("photoaf.jpg", "shot.jpg")   # fast video frame (1920x1080)


def track_shift(reference, frame, centre_px, half=45, search=14):
    """Shift (px) of the patch around centre_px between two live frames (template match)."""
    cx, cy = int(round(centre_px[0])), int(round(centre_px[1]))
    ref = cv2.cvtColor(reference[cy - half:cy + half, cx - half:cx + half], cv2.COLOR_BGR2GRAY)
    win = cv2.cvtColor(frame[cy - half - search:cy + half + search, cx - half - search:cx + half + search],
                       cv2.COLOR_BGR2GRAY)
    res = cv2.matchTemplate(win, ref, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    return np.array([loc[0] - search, loc[1] - search], dtype=float), float(score)


def step_to(arm, q_from, x_mm, y_mm, h_mm, direction, settle=0.5, max_turn_deg=6.0):
    """One small straight step of the tip (seeded IK, refuses posture jumps). Returns the angles."""
    r = arm.model.ik(table_to_robot(arm.cal, x_mm, y_mm, h_mm), direction=direction, seed=q_from)
    turn = float(np.degrees(np.abs(r.angles - q_from).max()))
    if not r.reachable or turn > max_turn_deg:
        raise pipeline.PipelineError(f"{arm.name}: step to h={h_mm:.1f} refused (turn {turn:.1f} deg)")
    if not arm.bus.move_joints(r.angles, speed=0.15):
        raise pipeline.PipelineError(f"{arm.name}: step to h={h_mm:.1f} blocked")
    time.sleep(settle)
    return r.angles


def changed_pixels(reference, frame, centre_px, half=70, level=28) -> int:
    """How many pixels around centre_px differ clearly between two live frames."""
    cx, cy = int(round(centre_px[0])), int(round(centre_px[1]))
    a = cv2.GaussianBlur(cv2.cvtColor(reference[cy - half:cy + half, cx - half:cx + half], cv2.COLOR_BGR2GRAY), (5, 5), 0)
    b = cv2.GaussianBlur(cv2.cvtColor(frame[cy - half:cy + half, cx - half:cx + half], cv2.COLOR_BGR2GRAY), (5, 5), 0)
    return int((cv2.absdiff(a, b) > level).sum())


def settle_tip(arm, target, q_cmd, tol_mm=0.4, rounds=4):
    """Closed loop on the encoders: shift the commanded angles until FK(measured angles) is at
    target (robot coordinates, m). Returns (measured angles, remaining error in mm)."""
    q_cmd = np.asarray(q_cmd, dtype=float).copy()
    lo = np.array([l[0] for l in arm.bus.JOINT_LIMITS]) + 0.01
    hi = np.array([l[1] for l in arm.bus.JOINT_LIMITS]) - 0.01
    for k in range(rounds + 1):
        time.sleep(0.4)
        qm = np.mean([arm.angles() for _ in range(3)], axis=0)
        err = float(np.linalg.norm(arm.model.fk(qm)[0] - target) * 1000.0)
        if err <= tol_mm or k == rounds:
            return qm, err
        try:
            goal = arm.model.line(qm, target, step_mm=3.0)[-1]
        except ValueError:
            return qm, err
        q_cmd = np.clip(q_cmd + (goal - qm), lo, hi)
        arm.bus.move_joints(q_cmd, speed=0.1)
