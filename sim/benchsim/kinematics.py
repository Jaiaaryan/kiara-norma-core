"""Kinematics + collision checking on a *planning copy* of the MuJoCo model.

- FK / Jacobians from MuJoCo (mj_kinematics, mj_jacSite)
- IK: damped least squares, position + tool-axis direction (roll about the probe is free),
  nullspace pull toward a rest posture, multi-seed, collision-filtered
- Collision check: arm geoms vs env / other arm / planning keep-out box, with a safety margin
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import mujoco
import numpy as np

from .scene import ARM_JOINTS


@dataclass
class IKResult:
    ok: bool
    q: np.ndarray
    pos_err: float
    ang_err_deg: float
    collision: list[str]


class Planning:
    """Holds the planning model (copy) + per-arm helpers. Thread-safety: use from one thread."""

    def __init__(self, xml: str, arm_names: list[str], safety_margin: float = 0.004, use_board_geometry: bool = False):
        self.model = mujoco.MjModel.from_xml_string(xml)
        self.data = mujoco.MjData(self.model)
        m = self.model
        self.arm_names = arm_names
        self.arm_geoms: dict[str, set[int]] = {}
        self.tip_geoms: set[int] = set()
        self.probe_geoms: set[int] = set()
        for a in arm_names:
            gs = {g for g in range(m.ngeom) if m.geom(g).name.startswith(f"{a}/") and m.geom_contype[g] == 2}
            self.arm_geoms[a] = gs
            for g in gs:
                n = m.geom(g).name
                if n.endswith("probe_tip"):
                    self.tip_geoms.add(g)
                if "/probe_" in n:
                    self.probe_geoms.add(g)
        all_arm = set().union(*self.arm_geoms.values())
        for g in all_arm:
            # needle probes may come close to each other (signal pin next to a GND pin): small margin between them
            m.geom_margin[g] = 0.0015 if g in self.probe_geoms else safety_margin
            m.geom_conaffinity[g] |= 8  # collide with keep-out box in planning
        self.board_geoms = {g for g in range(m.ngeom) if m.geom(g).name.startswith(("pcb", "pad:"))}
        self.component_geoms = {g for g in range(m.ngeom) if m.geom(g).name.startswith(("pcbc_", "pad:"))}
        if not use_board_geometry:
            # Real PCBs have unknown component heights -> plan against the keep-out box instead.
            for g in self.component_geoms:
                m.geom_contype[g] = 0
        self.cable_geoms = {g for g in range(m.ngeom) if m.geom_contype[g] == 4}
        self.keepout_geom = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "keepout")
        self.keepout_mocap = m.body_mocapid[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "keepout")]
        self.safety = safety_margin
        self.arms = {a: ArmKin(self, a) for a in arm_names}

    def set_keepout(self, center: np.ndarray, half: np.ndarray, yaw_deg: float = 0.0):
        g = self.keepout_geom
        self.model.geom_size[g] = half
        self.model.geom_rbound[g] = float(np.linalg.norm(half))
        self.data.mocap_pos[self.keepout_mocap] = center
        a = math.radians(yaw_deg) / 2
        self.data.mocap_quat[self.keepout_mocap] = [math.cos(a), 0, 0, math.sin(a)]

    def set_all(self, qs: dict[str, np.ndarray]):
        for a, q in qs.items():
            self.arms[a].write(q)

    def contacts(self, arm: str, allow: str = "none") -> list[tuple[str, str, float]]:
        """Run collision on the current planning data; return offending pairs involving `arm`.

        allow="probe": probe geoms may touch the board/pads/keep-out (guarded descent),
        allow="tip": only the tip may touch the board/pads/keep-out.
        """
        m, d = self.model, self.data
        mujoco.mj_kinematics(m, d)
        mujoco.mj_collision(m, d)
        mine = self.arms[arm].geoms
        bad = []
        for i in range(d.ncon):
            c = d.contact[i]
            g1, g2 = int(c.geom1), int(c.geom2)
            if g1 in self.cable_geoms or g2 in self.cable_geoms:
                continue
            if g1 not in mine and g2 not in mine:
                continue
            other = g2 if g1 in mine else g1
            own = g1 if g1 in mine else g2
            margin = max(float(m.geom_margin[g1]), float(m.geom_margin[g2]))
            if other == self.keepout_geom or other in self.board_geoms:
                if allow == "probe" and own in self.probe_geoms:
                    continue
                if allow == "tip" and own in self.tip_geoms:
                    continue
            # arm-vs-arm and arm-vs-env use the safety margin; keep-out box is a hard boundary
            limit = 0.0 if other == self.keepout_geom else margin
            if c.dist < limit - 1e-6:
                bad.append((m.geom(own).name, m.geom(other).name, float(c.dist)))
        return bad


class ArmKin:
    def __init__(self, pl: Planning, name: str):
        self.pl = pl
        m = pl.model
        self.name = name
        self.jids = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{name}/{j}") for j in ARM_JOINTS]
        self.qadr = np.array([m.jnt_qposadr[j] for j in self.jids])
        self.dadr = np.array([m.jnt_dofadr[j] for j in self.jids])
        self.lo = np.array([m.jnt_range[j][0] for j in self.jids])
        self.hi = np.array([m.jnt_range[j][1] for j in self.jids])
        self.tcp = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, f"{name}/tcp")
        self.gripper = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, f"{name}/Gripper_Base_v1_1")
        self.base = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, f"{name}/base")
        self.geoms = pl.arm_geoms[name]
        self.rest = np.zeros(7)

    def write(self, q):
        self.pl.data.qpos[self.qadr] = q

    def read(self):
        return self.pl.data.qpos[self.qadr].copy()

    def fk(self, q) -> tuple[np.ndarray, np.ndarray]:
        self.write(q)
        mujoco.mj_kinematics(self.pl.model, self.pl.data)
        return self.pl.data.site_xpos[self.tcp].copy(), self.pl.data.site_xmat[self.tcp].reshape(3, 3).copy()

    def jacp(self, q) -> np.ndarray:
        """3x7 position Jacobian of the TCP."""
        m, d = self.pl.model, self.pl.data
        self.write(q)
        mujoco.mj_kinematics(m, d)
        mujoco.mj_comPos(m, d)
        jp = np.zeros((3, m.nv))
        mujoco.mj_jacSite(m, d, jp, None, self.tcp)
        return jp[:, self.dadr].copy()

    def deflection(self, q, force: np.ndarray, kp: float) -> np.ndarray:
        """Static TCP displacement when `force` (N, world) acts on the tip and each joint is a torsion
        spring of stiffness kp (the servo position loop): dx = J kp^-1 J^T F."""
        J = self.jacp(q)
        return J @ (J.T @ force) / kp

    def base_pose(self):
        mujoco.mj_kinematics(self.pl.model, self.pl.data)
        return self.pl.data.xpos[self.base].copy(), self.pl.data.xmat[self.base].reshape(3, 3).copy()

    def clip(self, q):
        return np.clip(q, self.lo + 1e-3, self.hi - 1e-3)

    def ik(self, target: np.ndarray, axis: np.ndarray | None, seed: np.ndarray, iters: int = 250,
           pos_tol: float = 3e-4, ang_tol_deg: float = 1.0, rest: np.ndarray | None = None,
           cone_deg: float = 0.0) -> tuple[np.ndarray, float, float]:
        """axis: desired tool z-axis direction in world (e.g. [0,0,-1] = pointing down), None = position only.
        cone_deg: the tool axis may lie anywhere within this angle of `axis` (returned ae = angle beyond the cone).
        Damped least squares + nullspace pull. Gives up early on a seed that has stalled far from the goal
        (stuck on a joint limit) - most random seeds in solve() do, and they used to burn all 250 iterations."""
        m, d = self.pl.model, self.pl.data
        q = self.clip(seed.copy())
        rest = self.rest if rest is None else rest
        jacp = np.zeros((3, m.nv))
        jacr = np.zeros((3, m.nv))
        w_rot = 0.15  # m per rad
        lam2 = 0.02 ** 2
        nrow = 3 if axis is None else 6
        damp = lam2 * np.eye(nrow)
        J = np.empty((nrow, 7))
        e = np.empty(nrow)
        I7 = np.eye(7)
        mid = (self.lo + self.hi) / 2
        span = (self.hi - self.lo) / 2
        if axis is not None:
            ax0, ax1, ax2 = float(axis[0]), float(axis[1]), float(axis[2])
        pe = ae = 1e9
        stall_ref = 1e9   # error 25 iterations ago (stall check)
        for it in range(iters):
            self.write(q)
            mujoco.mj_kinematics(m, d)
            mujoco.mj_comPos(m, d)
            p = d.site_xpos[self.tcp]
            e[:3] = target - p
            pe = math.sqrt(float(e[0] * e[0] + e[1] * e[1] + e[2] * e[2]))
            if axis is not None:
                R = d.site_xmat[self.tcp]   # row-major 3x3: column 2 = elements 2, 5, 8
                z0, z1, z2 = float(R[2]), float(R[5]), float(R[8])
                c0, c1, c2 = z1 * ax2 - z2 * ax1, z2 * ax0 - z0 * ax2, z0 * ax1 - z1 * ax0   # z x axis
                sn = math.sqrt(c0 * c0 + c1 * c1 + c2 * c2)
                ae = math.degrees(math.atan2(sn, z0 * ax0 + z1 * ax1 + z2 * ax2))
                # inside the cone the orientation is free; outside, pull back only to the rim
                k = 1.0 if cone_deg <= 0 else 0.0 if ae <= cone_deg else 1.0 - cone_deg / ae
                ae = max(0.0, ae - cone_deg)
                e[3], e[4], e[5] = w_rot * k * c0, w_rot * k * c1, w_rot * k * c2
            else:
                ae = 0.0
            if pe < pos_tol and ae < ang_tol_deg:
                break
            if it and it % 25 == 0:
                err = pe + 0.003 * ae
                if err > 0.01 and err > 0.9 * stall_ref:   # >1 cm off and <10 % progress in 25 iterations: hopeless
                    break
                stall_ref = err
            mujoco.mj_jacSite(m, d, jacp, jacr if axis is not None else None, self.tcp)
            J[:3] = jacp[:, self.dadr]
            if axis is not None:
                J[3:] = w_rot * jacr[:, self.dadr] if k > 0 else 0.0   # zero rows = orientation unconstrained
            # limit step size for stability
            n = float(np.linalg.norm(e))
            ev = e * (0.05 / n) if n > 0.05 else e
            Jpinv = J.T @ np.linalg.inv(J @ J.T + damp)
            dq = Jpinv @ ev
            # nullspace: toward rest + away from joint limits
            pull = rest - q
            if axis is not None:
                pull[6] = 0.0   # roll about the probe axis is free: keep the seed's roll (carrier side) instead
            dq_null = 0.05 * pull - 0.05 * ((q - mid) / span) ** 3
            dq += dq_null - Jpinv @ (J @ dq_null)
            q = self.clip(q + dq)
        return q, pe, ae

    def side_axis(self, q) -> np.ndarray:
        """World direction of the gripper's +z side (where the carrier key sits)."""
        self.write(q)
        mujoco.mj_kinematics(self.pl.model, self.pl.data)
        return self.pl.data.xmat[self.gripper].reshape(3, 3)[:, 2].copy()

    def solve(self, target: np.ndarray, axis: np.ndarray | None, seeds: list[np.ndarray], others: dict[str, np.ndarray],
              allow: str = "none", rng: np.random.Generator | None = None, n_random: int = 12,
              prefer: np.ndarray | None = None, side_pref: np.ndarray | None = None, cone_deg: float = 0.0) -> IKResult:
        """side_pref: among collision-free solutions prefer the wrist roll whose +z side points this way."""
        rng = rng or np.random.default_rng(0)
        base = list(seeds)
        # same arm pose, wrist rolled about the probe axis -> lets the carrier turn away from obstacles
        rolled = []
        for s in base[:1]:
            for d in (math.pi / 2, -math.pi / 2, math.pi):
                r = s.copy()
                r[6] = np.clip(r[6] + d, self.lo[6], self.hi[6])
                rolled.append(r)
        seeds = base + rolled + [rng.uniform(self.lo * 0.7, self.hi * 0.7) for _ in range(n_random)]
        best: IKResult | None = None
        prefer = seeds[0] if prefer is None else prefer
        n_det = len(base) + len(rolled)
        for i, s in enumerate(seeds):
            if i == n_det and side_pref is None and best is not None and best.ok:
                # seed + wrist rolls already gave a collision-free pose: skip the random restarts. Not with a
                # side preference - there a random seed can find a better wrist posture (keeps the arms apart)
                break
            q, pe, ae = self.ik(target, axis, s, cone_deg=cone_deg)
            if pe > 1e-3 or ae > 2.0:
                continue
            self.pl.set_all(others)
            self.write(q)
            col = self.pl.contacts(self.name, allow=allow)
            res = IKResult(ok=not col, q=q, pos_err=pe, ang_err_deg=ae, collision=[f"{a}<->{b}" for a, b, _ in col[:4]])

            def cost(qq):
                c = float(np.linalg.norm(qq - prefer))
                if side_pref is not None:
                    c -= 2.0 * float(self.side_axis(qq) @ side_pref)
                return c
            if res.ok:
                if best is None or not best.ok or cost(q) < cost(best.q):
                    best = res
            elif best is None:
                best = res
        if best is None:
            return IKResult(ok=False, q=seeds[0], pos_err=float("inf"), ang_err_deg=float("inf"), collision=["unreachable"])
        return best

    def in_collision(self, q, others: dict[str, np.ndarray], allow: str = "none") -> list:
        self.pl.set_all(others)
        self.write(q)
        return self.pl.contacts(self.name, allow=allow)


def tilted_axes(base_xy: np.ndarray, target_xy: np.ndarray, max_tilt_deg: float, steps: int = 4,
                away_xy: np.ndarray | None = None) -> list[np.ndarray]:
    """Candidate probe directions, straight down first. Leaning = the tip points away from the robot base
    (wrist stays toward its own base). With away_xy (the other probe's tip) also lean so the wrist moves away
    from that point - two probes then come in from opposite sides like a flying-probe tester."""
    out = [np.array([0.0, 0.0, -1.0])]
    dirs = []
    v = target_xy - base_xy
    if np.linalg.norm(v) > 1e-6:
        dirs.append(v / np.linalg.norm(v))
    if away_xy is not None and np.linalg.norm(away_xy - target_xy) > 1e-6:
        a = (away_xy - target_xy) / np.linalg.norm(away_xy - target_xy)   # axis toward the other tip = wrist away
        if dirs and np.linalg.norm(a + dirs[0]) > 1e-6:
            dirs.append((a + dirs[0]) / np.linalg.norm(a + dirs[0]))
        dirs.append(a)
    if np.linalg.norm(v) > 1e-6:
        dirs.append(-v / np.linalg.norm(v))   # last resort: wrist away from its own base (targets close to the base)
    if not dirs or max_tilt_deg <= 0:
        return out
    for k in range(1, steps + 1):
        t = math.radians(max_tilt_deg * k / steps)
        for d in dirs:
            out.append(np.array([d[0] * math.sin(t), d[1] * math.sin(t), -math.cos(t)]))
    return out
