"""Top-down pick and place with a vertical gripper.

Every waypoint is solved before anything moves; if one is unreachable or would collide, nothing is sent.
Shape: open -> above (pre) -> down -> close -> ease grip -> up -> above target -> down -> open -> up.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from kiara.arm.client import ArmClient, ArmError
from kiara.config.settings import PARK, READY, Pose

PRE_Z = 0.06  # approach height of the tool point above the table
GRIP_Z = 0.008  # tool point (jaw tip edge) height when gripping a small object on the table
OPEN = 1.0
EASE = 0.02  # after a stalled close, re-send this much wider to stop straining (0.05 upstream dropped our block)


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


def approach_z(arm: ArmClient, x: float, y: float, yaw: float = 0.0) -> float:
    """Highest approach height up to PRE_Z that reaches (x, y); reach shrinks as the gripper rises."""
    for z in (PRE_Z, 0.05, 0.04, 0.03):
        if arm.can_reach(Pose(x, y, z, yaw)):
            return z
    raise ArmError("unreachable", f"no approach height reaches ({x:.3f}, {y:.3f})")


def pick(arm: ArmClient, x: float, y: float, yaw: float = 0.0, log: StepLog | None = None) -> dict:
    """Pick a small object at table point (x, y). Returns {'gripped': bool, 'grip': opening, 'log': [...]}."""
    log = log or StepLog()
    above, down = Pose(x, y, approach_z(arm, x, y, yaw), yaw), Pose(x, y, GRIP_Z, yaw)
    solve_all(arm, [above, down])
    log.add("open", arm.gripper(OPEN))
    _move(arm, above, log, "above_pick")
    _move(arm, down, log, "down_pick")
    close = log.add("close", arm.gripper(0.0))
    gripped = close["motion"]["status"] == "stalled"
    grip = arm.state()["gripper"]
    if gripped:
        log.add("ease_grip", arm.gripper(min(grip + EASE, OPEN)))
    _move(arm, above, log, "lift")
    return {"gripped": gripped, "grip": grip, "log": log.steps}


def place(arm: ArmClient, x: float, y: float, yaw: float = 0.0, log: StepLog | None = None) -> dict:
    """Put the held object down at table point (x, y) and lift clear."""
    log = log or StepLog()
    above, down = Pose(x, y, PRE_Z, yaw), Pose(x, y, GRIP_Z + 0.004, yaw)
    solve_all(arm, [above, down])
    _move(arm, above, log, "above_place")
    _move(arm, down, log, "down_place")
    at_place = arm.state()  # measured pose + motor steps while the object sits on the table
    log.add("release", arm.gripper(OPEN))
    _move(arm, above, log, "retreat")
    return {"state_at_place": at_place, "log": log.steps}


def go_ready(arm: ArmClient) -> dict:
    return arm.move_to(READY, execute=True)


def go_park(arm: ArmClient) -> dict:
    """Swing out of the world camera's view of the table (via READY to keep the path predictable)."""
    arm.move_to(READY, execute=True)
    return arm.move_to(PARK, execute=True)
