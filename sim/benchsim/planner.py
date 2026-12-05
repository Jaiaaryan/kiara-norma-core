"""Collision-free joint-space planning (RRT-Connect + shortcutting) and Cartesian line paths."""
from __future__ import annotations

import time

import numpy as np

from .kinematics import ArmKin


def _edge_free(arm: ArmKin, a: np.ndarray, b: np.ndarray, others, allow="none", step=0.025) -> bool:
    n = max(2, int(np.ceil(np.max(np.abs(b - a)) / step)) + 1)
    for s in np.linspace(0, 1, n)[1:]:
        if arm.in_collision(a + (b - a) * s, others, allow):
            return False
    return True


def plan_joint_path(arm: ArmKin, q_start: np.ndarray, q_goal: np.ndarray, others: dict, allow="none",
                    time_limit: float = 4.0, seed: int = 0) -> tuple[list[np.ndarray] | None, dict]:
    """RRT-Connect in the 7-D joint space. Returns waypoints (start..goal) or None."""
    t0 = time.time()
    info = {"method": "direct", "iterations": 0, "time": 0.0}
    if _edge_free(arm, q_start, q_goal, others, allow):
        info["time"] = time.time() - t0
        return [q_start, q_goal], info
    if arm.in_collision(q_goal, others, allow):
        info["error"] = "goal in collision"
        return None, info
    rng = np.random.default_rng(seed)
    lo, hi = arm.lo + 0.02, arm.hi - 0.02
    step = 0.15
    ta = {"nodes": [q_start], "parent": [-1]}
    tb = {"nodes": [q_goal], "parent": [-1]}

    def nearest(tree, q):
        d = np.linalg.norm(np.array(tree["nodes"]) - q, axis=1)
        return int(np.argmin(d))

    def extend(tree, q):
        i = nearest(tree, q)
        qn = tree["nodes"][i]
        d = q - qn
        dist = np.linalg.norm(d)
        q_new = q if dist <= step else qn + d / dist * step
        if _edge_free(arm, qn, q_new, others, allow):
            tree["nodes"].append(q_new)
            tree["parent"].append(i)
            return "reached" if dist <= step else "advanced", len(tree["nodes"]) - 1
        return "trapped", -1

    def connect(tree, q):
        while True:
            s, idx = extend(tree, q)
            if s != "advanced":
                return s, idx

    def path_to_root(tree, i):
        p = []
        while i != -1:
            p.append(tree["nodes"][i])
            i = tree["parent"][i]
        return p

    info["method"] = "rrt-connect"
    it = 0
    while time.time() - t0 < time_limit:
        it += 1
        q_rand = q_goal if rng.random() < 0.1 else rng.uniform(lo, hi)
        s, ia = extend(ta, q_rand)
        if s != "trapped":
            s2, ib = connect(tb, ta["nodes"][ia])
            if s2 == "reached":
                pa = path_to_root(ta, ia)[::-1]
                pb = path_to_root(tb, ib)
                path = pa + pb[1:]
                if not np.allclose(path[0], q_start):
                    path = path[::-1]
                info.update(iterations=it, time=time.time() - t0, raw_waypoints=len(path))
                path = shortcut(arm, path, others, allow, rng)
                info["waypoints"] = len(path)
                return path, info
        ta, tb = tb, ta
    info.update(iterations=it, time=time.time() - t0, error="timeout")
    return None, info


def shortcut(arm: ArmKin, path: list[np.ndarray], others, allow, rng, iters: int = 60) -> list[np.ndarray]:
    path = list(path)
    for _ in range(iters):
        if len(path) <= 2:
            break
        i, j = sorted(rng.choice(len(path), 2, replace=False))
        if j - i < 2:
            continue
        if _edge_free(arm, path[i], path[j], others, allow):
            path = path[: i + 1] + path[j:]
    return path


def cartesian_line(arm: ArmKin, q_start: np.ndarray, p_goal: np.ndarray, axis: np.ndarray | None, others: dict,
                   allow="none", step: float = 0.002) -> tuple[list[np.ndarray] | None, str]:
    """Straight TCP line from current pose to p_goal (IK chained along the line, keeping the tool axis)."""
    p0, R0 = arm.fk(q_start)
    if axis is None:
        axis = R0[:, 2]
    n = max(2, int(np.ceil(np.linalg.norm(p_goal - p0) / step)) + 1)
    qs = [q_start]
    q = q_start
    for s in np.linspace(0, 1, n)[1:]:
        p = p0 + (p_goal - p0) * s
        q_next, pe, ae = arm.ik(p, axis, q, iters=60, rest=q)
        if pe > 1e-3 or ae > 2.0:
            return None, f"line unreachable at s={s:.2f} (err {pe * 1000:.1f} mm)"
        if np.max(np.abs(q_next - q)) > 0.25:
            return None, "joint jump on cartesian line (near singularity)"
        if arm.in_collision(q_next, others, allow):
            return None, f"collision on cartesian line at s={s:.2f}"
        qs.append(q_next)
        q = q_next
    return qs, "ok"
