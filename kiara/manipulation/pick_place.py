"""Top-down pick and place with a vertical gripper.

Every waypoint is solved before anything moves; if one is unreachable or would collide, nothing is sent.
Shape: open -> above (pre) -> down -> close -> squeeze -> up -> above target -> down -> open -> up.
Vertical legs (down / up) are cut into 1 cm steps: one joint-space move between two heights swings the
jaws sideways on the way, which knocked the released object over (seen on hardware 2026-12-04).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from kiara.arm.client import ArmClient, ArmError
from kiara.config.settings import ACCEL, ACCEL_PER_SPEED, MAX_SPEED, PARK, READY, SPEED, TRAVEL_SPEED, Pose

PRE_Z = 0.06  # approach height of the tool point above the table
GRIP_Z = 0.008  # tool point (jaw tip edge) height when gripping a small object on the table
OPEN = 0.92  # fully open (1.0) drives the jaws against their stop and the servo strains (stalled, 2026-12-05)
GRASP_MIN = 0.04  # jaws that stop at least this open (2 mm of 50) after a close are holding something
SQUEEZE = 0.03  # then keep pressing this far past where the object stopped them (easing open dropped the block)
DROP_Z = GRIP_Z + 0.010  # let go this high: lower drags the object, higher makes it bounce away
RELEASE_EXTRA = 0.35  # open this much wider than the grip when letting go (full open sweeps the jaws)
RELEASE_WAIT_S = 0.4  # let the object settle before the jaws rise
STEP_Z = 0.01  # vertical leg step near the table
SLOW_Z = 0.03  # below this height: STEP_Z steps at the slow speed. At or above it: STEP_Z_HIGH steps at the fast speed
STEP_Z_HIGH = 0.02
TRAVEL_ZS = (0.08, 0.07, 0.06, 0.05, 0.04)  # heights tried, highest first, for crossing the table
STEP_XY = 0.04  # metres per waypoint when crossing the table (at the fast speed)
OFF_TARGET = 0.015  # metres: a move that stops ('stalled') further than this from its target is blocked, not just short
travel_speed = TRAVEL_SPEED  # servo speed of the legs above SLOW_Z; set_travel_speed() changes it
SETTLE_TOL = 0.001  # metres: settle() stops when the arm reads this close to the target
SETTLE_MAX = 0.012  # metres: the most settle() shifts a command to pull the arm onto the target
CONTACT_Z = 0.006  # metres above the commanded height at which a stalled descent counts as touching something
# Long joint-space moves are not safe: each servo runs at its own speed, so the shoulder and elbow drop before the
# base finishes turning and the jaws swing into the table (hit hard on hardware 2026-12-04, PARK -> next spot).
# Every transfer is therefore: straight up, short steps along an arc around the base, straight down.


@dataclass
class StepLog:
    steps: list[dict] = field(default_factory=list)

    def add(self, name: str, result: dict) -> dict:
        self.steps.append({"step": name, "status": (result.get("motion") or {}).get("status"),
                           "gripper": result.get("gripper")})
        return result


def solve_all(arm: ArmClient, poses: list[Pose]) -> None:
    for p in poses:
        r = arm.move_to(p)
        if not r.get("reachable"):
            raise ArmError("unreachable", f"{p} is not reachable", r)


def _move(arm: ArmClient, p: Pose, log: StepLog, name: str, fast: bool = False) -> dict:
    """One executed move. fast: the upper speed limit, for legs well above the table. A 'stalled' move is accepted
    when the tool point still ended within OFF_TARGET of the target (loaded servos stop a little short); further
    off, something is in the way and the sequence stops."""
    speed, accel = (travel_speed, round(travel_speed * ACCEL_PER_SPEED)) if fast else (SPEED, ACCEL)
    r = log.add(name, arm.move_to(p, execute=True, speed=speed, accel=accel))
    status = r["motion"]["status"]
    if status in ("timeout", "unknown"):
        raise ArmError(f"motion_{status}", f"{name}: motion {status}; read the arm state before continuing", r)
    if status == "stalled":
        at = arm.state()["pose"]["position"]
        r["off_m"] = math.dist((at["x"], at["y"], at["z"]), (p.x, p.y, p.z))
        r["above_m"] = at["z"] - p.z
    return r


def set_travel_speed(speed: int) -> int:
    """Choose the servo speed (SPEED..MAX_SPEED) of the legs above SLOW_Z for every later move in this process.
    The last SLOW_Z above the table always runs at SPEED / ACCEL."""
    global travel_speed
    if not SPEED <= speed <= MAX_SPEED:
        raise ValueError(f"speed is a number from {SPEED} to {MAX_SPEED}")
    travel_speed = int(speed)
    return travel_speed


def _heights(z_from: float, z_to: float) -> list[float]:
    """Heights to pass through from z_from to z_to: STEP_Z_HIGH apart above SLOW_Z, STEP_Z apart below it."""
    out, z, down = [], z_from, z_to < z_from
    while abs(z_to - z) > 1e-9:
        if down:
            step = STEP_Z_HIGH if z - STEP_Z_HIGH >= SLOW_Z - 1e-9 else (z - SLOW_Z if z > SLOW_Z + 1e-9 else STEP_Z)
            z = max(z_to, z - step)
        else:
            z = min(z_to, z + (STEP_Z if z < SLOW_Z - 1e-9 else STEP_Z_HIGH))
        out.append(round(z, 6))
    return out


def _vertical(arm: ArmClient, x: float, y: float, z_from: float, z_to: float, yaw: float,
              log: StepLog, name: str) -> dict:
    """Go from z_from to z_to at (x, y) in steps so the tool point stays on the vertical line."""
    zs = _heights(z_from, z_to)
    r: dict = {}
    for i, z in enumerate(zs, start=1):
        r = _move(arm, Pose(x, y, z, yaw), log, f"{name}_{i}/{len(zs)}", fast=z >= SLOW_Z)
        if r["motion"]["status"] == "stalled":
            if z_to < z_from and r["above_m"] > CONTACT_Z:  # going down and held up: touched something, never push on
                log.add(f"{name}_contact", {"motion": {"status": "contact"}})
                break
            if r["off_m"] > OFF_TARGET:
                raise ArmError("blocked", f"{name}: stopped {r['off_m'] * 1000:.0f} mm from the target", r)
    return r


def _arc(x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    """Waypoints from (x0, y0) to (x1, y1) interpolating radius and bearing around the base, <= STEP_XY apart."""
    r0, r1 = math.hypot(x0, y0), math.hypot(x1, y1)
    a0, a1 = math.atan2(y0, x0), math.atan2(y1, x1)
    length = abs(r1 - r0) + max(r0, r1) * abs(a1 - a0)
    n = max(1, math.ceil(length / STEP_XY))
    return [((r0 + (r1 - r0) * k / n) * math.cos(a0 + (a1 - a0) * k / n),
             (r0 + (r1 - r0) * k / n) * math.sin(a0 + (a1 - a0) * k / n)) for k in range(1, n + 1)]


def travel(arm: ArmClient, to: Pose, log: StepLog, name: str) -> dict:
    """Up, across (short arc steps), down. All waypoints are solved before anything moves."""
    here = arm.state()["pose"]["position"]
    hx, hy, hz = here["x"], here["y"], here["z"]
    if math.hypot(to.x - hx, to.y - hy) < 0.005:
        return _vertical(arm, to.x, to.y, hz, to.z, to.yaw, log, f"{name}_vert")
    for tz in TRAVEL_ZS:
        cz = tz  # crossing height; the last leg rises or lowers to to.z
        path = [Pose(x, y, cz, to.yaw) for x, y in _arc(hx, hy, to.x, to.y)]
        if all(arm.can_reach(p) for p in [Pose(hx, hy, cz, to.yaw), *path]):
            break
    else:
        raise ArmError("unreachable", f"no safe travel height from ({hx:.3f}, {hy:.3f}) to ({to.x:.3f}, {to.y:.3f})")
    if abs(cz - hz) > 0.002:
        _vertical(arm, hx, hy, hz, cz, to.yaw, log, f"{name}_up" if cz > hz else f"{name}_settle")
    for i, p in enumerate(path):
        r = _move(arm, p, log, f"{name}_across_{i + 1}/{len(path)}", fast=True)
        if r["motion"]["status"] == "stalled" and r["off_m"] > OFF_TARGET:
            raise ArmError("blocked", f"{name}: stopped {r['off_m'] * 1000:.0f} mm from the target", r)
    return _vertical(arm, to.x, to.y, cz, to.z, to.yaw, log, f"{name}_down") if abs(cz - to.z) > 0.002 else {}


def settle(arm: ArmClient, to: Pose, log: StepLog, name: str, tol: float = SETTLE_TOL, tries: int = 4) -> float:
    """Bring the arm's own reading onto `to` once it is close. Returns the distance left (metres).

    The service accepts a move when every servo is within 15 steps of its goal, which leaves the tool point 2 to 4 mm
    off; the servos do not act on a goal change that small. So the miss is added to the command and accumulated
    until they do (2026-12-05: 3.6 mm off became 1.6 mm in three rounds). Never asks for more than SETTLE_MAX off.
    """
    def miss() -> tuple[float, float, float]:
        at = arm.state()["pose"]["position"]
        return to.x - at["x"], to.y - at["y"], to.z - at["z"]

    add, left = [0.0, 0.0, 0.0], miss()
    for i in range(tries):
        if math.hypot(*left) <= tol or math.hypot(*left) > OFF_TARGET:
            break
        add = [max(-SETTLE_MAX, min(SETTLE_MAX, a + d)) for a, d in zip(add, left)]
        _move(arm, Pose(to.x + add[0], to.y + add[1], max(0.0, to.z + add[2]), to.yaw), log, f"{name}_settle_{i + 1}")
        left = miss()
    return math.hypot(*left)


def approach_z(arm: ArmClient, x: float, y: float, yaw: float = 0.0) -> float:
    """Highest approach height up to PRE_Z that reaches (x, y); reach shrinks as the gripper rises."""
    for z in (PRE_Z, 0.05, 0.04, 0.03):
        if arm.can_reach(Pose(x, y, z, yaw)):
            return z
    raise ArmError("unreachable", f"no approach height reaches ({x:.3f}, {y:.3f})")


def grasp(arm: ArmClient, log: StepLog) -> tuple[bool, float]:
    """Close on whatever is between the jaws. Held = the jaws stopped GRASP_MIN or more short of closed; then
    squeeze SQUEEZE further so a loaded joint cannot shake it loose. Returns (held, opening where they stopped)."""
    log.add("close", arm.gripper(0.0))
    grip = arm.state()["gripper"]
    held = grip >= GRASP_MIN
    if held:
        log.add("squeeze", arm.gripper(max(grip - SQUEEZE, 0.0)))
    return held, grip


def pick(arm: ArmClient, x: float, y: float, yaw: float = 0.0, log: StepLog | None = None) -> dict:
    """Pick a small object at table point (x, y). Returns {'gripped': bool, 'grip': opening, 'log': [...]}."""
    log = log or StepLog()
    above, down = Pose(x, y, approach_z(arm, x, y, yaw), yaw), Pose(x, y, GRIP_Z, yaw)
    solve_all(arm, [above, down])
    log.add("open", arm.gripper(OPEN))
    travel(arm, above, log, "to_pick")
    _vertical(arm, x, y, above.z, down.z, yaw, log, "down_pick")
    gripped, grip = grasp(arm, log)
    _vertical(arm, x, y, down.z, above.z, yaw, log, "lift")
    return {"gripped": gripped, "grip": grip, "log": log.steps}


def place(arm: ArmClient, x: float, y: float, yaw: float = 0.0, grip: float = 0.2,
          log: StepLog | None = None) -> dict:
    """Put the held object down at table point (x, y), let go gently and rise straight up."""
    log = log or StepLog()
    above, down = Pose(x, y, approach_z(arm, x, y, yaw), yaw), Pose(x, y, DROP_Z, yaw)
    solve_all(arm, [above, down])
    travel(arm, above, log, "to_place")
    _vertical(arm, x, y, above.z, down.z, yaw, log, "down_place")
    at_place = arm.state()  # measured pose + motor steps while the object sits on the table
    log.add("release", arm.gripper(min(grip + RELEASE_EXTRA, OPEN)))
    time.sleep(RELEASE_WAIT_S)
    _vertical(arm, x, y, down.z, above.z, yaw, log, "retreat")
    return {"state_at_place": at_place, "log": log.steps}


def go_ready(arm: ArmClient) -> dict:
    return travel(arm, READY, StepLog(), "to_ready")


def go_park(arm: ArmClient) -> dict:
    """Swing out of the world camera's view of the table: up, along an arc around the base, down."""
    return travel(arm, PARK, StepLog(), "to_park")
