"""Top-down pick and place with a vertical gripper.

Every waypoint is solved before anything moves; if one is unreachable or would collide, nothing is sent.
Shape: open -> above (pre) -> down -> close -> squeeze -> up -> above target -> down -> open -> up.
Vertical legs (down / up) are cut into 1 cm steps: one joint-space move between two heights swings the
jaws sideways on the way, which knocked the released object over (seen on hardware 2026-12-04).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from kiara.arm.client import ArmClient, ArmError
from kiara.config.settings import PARK, READY, Pose

PRE_Z = 0.06  # approach height of the tool point above the table
GRIP_Z = 0.008  # tool point (jaw tip edge) height when gripping a small object on the table
OPEN = 1.0
GRASP_MIN = 0.04  # jaws that stop at least this open (2 mm of 50) after a close are holding something
SQUEEZE = 0.03  # then keep pressing this far past where the object stopped them (easing open dropped the block)
DROP_Z = GRIP_Z + 0.010  # let go this high: lower drags the object, higher makes it bounce away
RELEASE_EXTRA = 0.35  # open this much wider than the grip when letting go (full open sweeps the jaws)
RELEASE_WAIT_S = 0.4  # let the object settle before the jaws rise
STEP_Z = 0.01  # vertical leg step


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


def _move(arm: ArmClient, p: Pose, log: StepLog, name: str) -> dict:
    r = log.add(name, arm.move_to(p, execute=True))
    status = r["motion"]["status"]
    if status in ("timeout", "unknown"):
        raise ArmError(f"motion_{status}", f"{name}: motion {status}; read the arm state before continuing", r)
    return r


def _vertical(arm: ArmClient, x: float, y: float, z_from: float, z_to: float, yaw: float,
              log: StepLog, name: str) -> dict:
    """Go from z_from to z_to at (x, y) in STEP_Z steps so the tool point stays on the vertical line."""
    n = max(1, round(abs(z_to - z_from) / STEP_Z))
    r: dict = {}
    for i in range(1, n + 1):
        r = _move(arm, Pose(x, y, z_from + (z_to - z_from) * i / n, yaw), log, f"{name}_{i}/{n}")
    return r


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
    _move(arm, above, log, "above_pick")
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
    _move(arm, above, log, "above_place")
    _vertical(arm, x, y, above.z, down.z, yaw, log, "down_place")
    at_place = arm.state()  # measured pose + motor steps while the object sits on the table
    log.add("release", arm.gripper(min(grip + RELEASE_EXTRA, OPEN)))
    time.sleep(RELEASE_WAIT_S)
    _vertical(arm, x, y, down.z, above.z, yaw, log, "retreat")
    return {"state_at_place": at_place, "log": log.steps}


def go_ready(arm: ArmClient) -> dict:
    return arm.move_to(READY, execute=True)


def go_park(arm: ArmClient) -> dict:
    """Swing out of the world camera's view of the table (via READY to keep the path predictable)."""
    arm.move_to(READY, execute=True)
    return arm.move_to(PARK, execute=True)
