"""Time parameterisation with ruckig (jerk-limited, time-optimal).

- Joint paths: one rest-to-rest ruckig segment per waypoint pair with Phase synchronisation
  -> every segment is a straight line in joint space, so the collision-checked path is followed exactly.
- Dense paths (Cartesian lines): a 1-DOF ruckig profile s(t) in [0,1] drives interpolation along the path.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from ruckig import InputParameter, Result, Ruckig, Synchronization, Trajectory


@dataclass
class JointTrajectory:
    times: np.ndarray            # (N,) sample times
    q: np.ndarray                # (N, 7) positions
    qd: np.ndarray               # (N, 7) velocities
    meta: dict = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return float(self.times[-1]) if len(self.times) else 0.0

    def sample(self, t: float) -> np.ndarray:
        if t <= 0:
            return self.q[0]
        if t >= self.duration:
            return self.q[-1]
        i = int(np.searchsorted(self.times, t)) - 1
        i = max(0, min(i, len(self.times) - 2))
        a = (t - self.times[i]) / (self.times[i + 1] - self.times[i])
        return self.q[i] * (1 - a) + self.q[i + 1] * a


def _segment(q0, q1, vmax, amax, jmax, dt, v0=None, v1=None):
    dof = len(q0)
    otg = Ruckig(dof)
    inp = InputParameter(dof)
    inp.current_position = list(q0)
    inp.current_velocity = list(v0) if v0 is not None else [0.0] * dof
    inp.current_acceleration = [0.0] * dof
    inp.target_position = list(q1)
    inp.target_velocity = list(v1) if v1 is not None else [0.0] * dof
    inp.target_acceleration = [0.0] * dof
    inp.max_velocity = list(vmax)
    inp.max_acceleration = list(amax)
    inp.max_jerk = list(jmax)
    inp.synchronization = Synchronization.Phase
    traj = Trajectory(dof)
    res = otg.calculate(inp, traj)
    if res not in (Result.Working, Result.Finished):
        inp.synchronization = Synchronization.Time
        res = otg.calculate(inp, traj)
        if res not in (Result.Working, Result.Finished):
            raise RuntimeError(f"ruckig failed: {res}")
    T = traj.duration
    n = max(2, int(np.ceil(T / dt)) + 1)
    ts = np.linspace(0, T, n)
    qs, vs = [], []
    for t in ts:
        p, v, _ = traj.at_time(float(t))
        qs.append(p)
        vs.append(v)
    return ts, np.array(qs), np.array(vs)


def time_parameterize(path: list[np.ndarray], vmax, amax, jmax, speed: float = 1.0, dt: float = 0.01) -> JointTrajectory:
    speed = float(np.clip(speed, 0.02, 1.0))
    v = np.asarray(vmax) * speed
    a = np.asarray(amax) * speed
    j = np.asarray(jmax) * speed
    T, Q, V = [np.zeros(1)], [np.asarray(path[0])[None]], [np.zeros((1, len(path[0])))]
    t_off = 0.0
    for q0, q1 in zip(path[:-1], path[1:]):
        if np.allclose(q0, q1, atol=1e-6):
            continue
        ts, qs, vs = _segment(q0, q1, v, a, j, dt)
        T.append(ts[1:] + t_off)
        Q.append(qs[1:])
        V.append(vs[1:])
        t_off += ts[-1]
    return JointTrajectory(np.concatenate(T), np.vstack(Q), np.vstack(V), {"segments": len(path) - 1, "speed": speed})


def dense_path_trajectory(path: list[np.ndarray], cart_len: float, v_cart: float, a_cart: float = 0.2,
                          j_cart: float = 2.0, speed: float = 1.0, dt: float = 0.005,
                          fast_until: float | None = None, v_fast: float | None = None,
                          a_fast: float = 0.6, j_fast: float = 8.0) -> JointTrajectory:
    """Follow a dense joint path with a smooth jerk-limited 1-D profile along its arc length.

    fast_until (m along the line) + v_fast: two-speed move - travel at v_fast, arrive at fast_until already
    slowed to v_cart, then creep at v_cart to the end (guarded descent: fast through free air, slow near contact)."""
    speed = float(np.clip(speed, 0.02, 1.0))
    P = np.asarray(path)
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    s_nodes = np.r_[0, np.cumsum(seg)]
    if s_nodes[-1] < 1e-9:
        return JointTrajectory(np.zeros(1), P[:1], np.zeros((1, P.shape[1])))
    s_nodes /= s_nodes[-1]
    L = max(cart_len, 1e-4)
    v, a, j = v_cart * speed / L, a_cart * speed / L, j_cart * speed / L
    s1 = (fast_until or 0.0) / L
    if v_fast and v_fast > v_cart and 0.05 < s1 < 0.98:
        vf, af, jf = v_fast * speed / L, a_fast * speed / L, j_fast * speed / L
        t1, ss1, _ = _segment([0.0], [s1], [vf], [af], [jf], dt, v1=[v])
        t2, ss2, _ = _segment([s1], [1.0], [v], [a], [j], dt, v0=[v])
        ts = np.r_[t1, t2[1:] + t1[-1]]
        s = np.r_[ss1[:, 0], ss2[1:, 0]]
    else:
        ts, ss, _ = _segment([0.0], [1.0], [v], [a], [j], dt)
        s = ss[:, 0]
    s = np.clip(s, 0, 1)
    q = np.stack([np.interp(s, s_nodes, P[:, k]) for k in range(P.shape[1])], axis=1)
    qd = np.gradient(q, ts, axis=0) if len(ts) > 1 else np.zeros_like(q)
    return JointTrajectory(ts, q, qd, {"cartesian": True, "length_m": cart_len})
