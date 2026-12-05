"""Thin, safety-clamped client for the elrobot-ik HTTP API (solve, move, gripper, torque, state)."""

from __future__ import annotations

from typing import Any

import httpx

from kiara.config.settings import (
    ACCEL,
    ARM_ID,
    IK_URL,
    MAX_ACCEL,
    MAX_SPEED,
    SPEED,
    MOTION_BOX_X,
    MOTION_BOX_Y,
    MOTION_BOX_Z,
    VERTICAL_ROLL,
    Pose,
)


JAW_PRESS = 0.006  # of the jaw range: how far past an object the jaws are held (inside the service's arrival tolerance)
JAW_EASE = 0.02  # how far back from their open stop


class ArmError(RuntimeError):
    def __init__(self, code: str, detail: str, context: Any = None):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.context = code, detail, context


def in_workspace(p: Pose) -> bool:
    return (MOTION_BOX_X[0] <= p.x <= MOTION_BOX_X[1]
            and MOTION_BOX_Y[0] <= p.y <= MOTION_BOX_Y[1]
            and MOTION_BOX_Z[0] <= p.z <= MOTION_BOX_Z[1])


class ArmClient:
    def __init__(self, base_url: str = IK_URL, arm_id: str = ARM_ID, timeout: float = 30.0):
        self.arm_id = arm_id
        self.http = httpx.Client(base_url=base_url, timeout=timeout)
        self._grip: float | None = None  # jaw opening last commanded here; sent along with every executed move
        self._goal: dict | None = None  # position and orientation of the last executed move

    # --- reads -----------------------------------------------------------------------------
    def _json(self, r: httpx.Response) -> Any:
        body = r.json()
        if r.status_code >= 400:
            raise ArmError(body.get("error", str(r.status_code)), body.get("detail", ""), body.get("context"))
        return body

    def health(self) -> dict:
        return self._json(self.http.get("/health"))

    def state(self) -> dict:
        arms = self._json(self.http.get("/arms"))
        for a in arms:
            if a["id"] == self.arm_id:
                return a
        raise ArmError("unknown_arm", f"{self.arm_id} not in {[a['id'] for a in arms]}")

    # --- motion ----------------------------------------------------------------------------
    def move_to(self, p: Pose, *, execute: bool = False, gripper: float | None = None,
                speed: int = SPEED, accel: int = ACCEL) -> dict:
        """Vertical-gripper move. Solve-only unless execute=True. Raises ArmError on 4xx/5xx."""
        if not in_workspace(p):
            raise ArmError("outside_workspace", f"{p} is outside the configured workspace box")
        body: dict[str, Any] = {
            "position": {"x": p.x, "y": p.y, "z": p.z},
            "orientation": {"rpy": {"roll": VERTICAL_ROLL, "pitch": 0.0, "yaw": p.yaw}},
            "execute": execute,
            "speed": min(speed, MAX_SPEED),
            "accel": min(accel, MAX_ACCEL),
        }
        # The IK service switches torque on only for the motors a command writes, and each command first takes the
        # whole bus out of Station's mirroring, which drops torque on all 8 (seen on hardware 2026-12-05: a
        # gripper-only command left the arm limp and it fell; an arm-only move left the jaws limp). So every executed
        # move also writes the jaws, at the opening they were last sent to.
        if gripper is not None:
            body["gripper"] = gripper
        elif execute:
            if self._grip is None:  # first move from this client: keep the jaws where they are
                self._grip = self.state().get("gripper")
            if self._grip is not None:
                body["gripper"] = self._grip
        r = self._json(self.http.post(f"/arms/{self.arm_id}/move-to", json=body))
        if execute:
            self._goal = {"position": body["position"], "orientation": body["orientation"]}
            if "gripper" in body:
                self._grip = body["gripper"]
        return r

    def can_reach(self, p: Pose) -> bool:
        """Solve only: True when the pose is inside the motion box, reachable and collision-free."""
        try:
            return bool(self.move_to(p).get("reachable"))
        except ArmError as e:
            if e.code in ("unreachable", "collision", "outside_workspace"):
                return False
            raise

    def gripper(self, open_: float, speed: int = SPEED, accel: int = ACCEL) -> dict:
        """Set the jaw opening (0 closed .. 1 open) while the arm holds the pose it is in.

        Sent as a move to the present pose with the new opening, so all 8 motors keep torque (see move_to). Where the
        present pose cannot be solved (the arm lies limp on the table), the jaws alone are driven, which leaves the
        arm limp: the result then carries 'arm_held': False.
        """
        self._grip = open_
        limits = {"speed": min(speed, MAX_SPEED), "accel": min(accel, MAX_ACCEL)}
        pose = self.state().get("pose")
        if pose:
            # hold the pose last asked for, when the arm is still there: the measured pose sags a few millimetres
            # under load, and holding that instead would let the arm sink a little with every jaw command
            at, goal = pose["position"], self._goal
            near = goal and max(abs(at[k] - goal["position"][k]) for k in "xyz") < 0.02
            body = (goal if near else {"position": at, "orientation": {"rpy": pose["rpy"]}}) | {
                "gripper": open_, "execute": True, **limits}
            try:
                return self._after_jaws(self._json(self.http.post(f"/arms/{self.arm_id}/move-to", json=body)),
                                        open_) | {"arm_held": True}
            except ArmError as e:
                if e.code not in ("unreachable", "collision"):
                    raise
        r = self._json(self.http.post(f"/arms/{self.arm_id}/gripper", json={"open": open_, **limits}))
        return self._after_jaws(r, open_) | {"arm_held": False}

    def _after_jaws(self, r: dict, asked: float) -> dict:
        """When the jaws stopped short of what was asked (on an object, or against their own stop), later moves
        hold them just past where they stopped. Asking for the unreachable opening with every move made each one
        wait out the service's retries and report 'stalled' (2026-12-05: a carry took twice as long)."""
        if (r.get("motion") or {}).get("status") == "stalled":
            at = self.state()["gripper"]
            self._grip = max(0.0, at - JAW_PRESS) if asked < at else max(0.0, at - JAW_EASE)
        return r

    def torque(self, enabled: bool) -> dict:
        return self._json(self.http.post(f"/arms/{self.arm_id}/torque", json={"enabled": enabled}))
