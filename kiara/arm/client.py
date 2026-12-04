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
        if gripper is not None:
            body["gripper"] = gripper
        return self._json(self.http.post(f"/arms/{self.arm_id}/move-to", json=body))

    def can_reach(self, p: Pose) -> bool:
        """Solve only: True when the pose is inside the motion box, reachable and collision-free."""
        try:
            return bool(self.move_to(p).get("reachable"))
        except ArmError as e:
            if e.code in ("unreachable", "collision", "outside_workspace"):
                return False
            raise

    def gripper(self, open_: float, speed: int = SPEED, accel: int = ACCEL) -> dict:
        return self._json(self.http.post(f"/arms/{self.arm_id}/gripper",
                                         json={"open": open_, "speed": min(speed, MAX_SPEED),
                                               "accel": min(accel, MAX_ACCEL)}))

    def torque(self, enabled: bool) -> dict:
        return self._json(self.http.post(f"/arms/{self.arm_id}/torque", json={"enabled": enabled}))
