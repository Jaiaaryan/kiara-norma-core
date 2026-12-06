"""Atomic robot skills used by the AI agent / plan executor / manual UI.

Every skill: plan (collision-free, planning copy) -> time-parameterise (ruckig) -> execute (controller) -> report.
Coordinates: world metres unless `frame="fixture"` (mm on the fixture plate, origin = plate centre, x right, y back).
"""
from __future__ import annotations

import asyncio
import math
import time

import numpy as np

from .kinematics import tilted_axes
from .planner import cartesian_line, plan_joint_path
from .sim import Guard, Simulator
from .trajectory import dense_path_trajectory, time_parameterize


class SkillError(Exception):
    pass


class Skills:
    def __init__(self, sim: Simulator):
        self.sim = sim

    # ---------------------------------------------------------------- helpers
    @property
    def mot(self):
        """Motion limits. Real mode: velocity / acceleration / jerk scaled by real.vmax_scale (default 0.5)."""
        m = self.sim.cfg["motion"]
        if self.sim.mode != "real":
            return m
        k = float((self.sim.cfg.get("real") or {}).get("vmax_scale", 0.5))
        return {**m, "vmax": [v * k for v in m["vmax"]], "amax": [v * k for v in m["amax"]], "jmax": [v * k for v in m["jmax"]]}

    def _others(self, arm: str) -> dict:
        return {a: q for a, q in self.sim.all_q().items() if a != arm}

    def _arm(self, arm: str):
        if arm not in self.sim.ctrl:
            raise SkillError(f"unknown arm '{arm}' (have {list(self.sim.ctrl)})")
        return self.sim.planning.arms[arm]

    def fixture_to_world(self, x_mm: float, y_mm: float) -> np.ndarray:
        fx = self.sim.cfg["fixture"]
        a = math.radians(fx["yaw_deg"])
        x, y = x_mm / 1000, y_mm / 1000
        return np.array([fx["pos"][0] + x * math.cos(a) - y * math.sin(a), fx["pos"][1] + x * math.sin(a) + y * math.cos(a)])

    def world_to_fixture(self, x: float, y: float) -> tuple[float, float]:
        fx = self.sim.cfg["fixture"]
        a = -math.radians(fx["yaw_deg"])
        dx, dy = x - fx["pos"][0], y - fx["pos"][1]
        return (1000 * (dx * math.cos(a) - dy * math.sin(a)), 1000 * (dx * math.sin(a) + dy * math.cos(a)))

    async def _run(self, arm: str, traj, guard=None, label=""):
        with self.sim.lock:
            if self.sim.estop:
                raise SkillError("E-stop is latched")
            if not self.sim.arm_live(arm):
                raise SkillError(f"{arm}: torque is off on the real arm (Settings -> Robot hardware -> hold torque)")
            self.sim.execute(arm, traj, guard, label)
        t0 = time.time()
        while not self.sim.ctrl[arm].done.is_set():
            await asyncio.sleep(0.02)
            if time.time() - t0 > 120:
                self.sim.halt(arm)
                raise SkillError("motion timeout")
        return time.time() - t0

    def _plan_to_q(self, arm: str, q_goal: np.ndarray, allow="none"):
        ak = self._arm(arm)
        q0 = self.sim.arm_q(arm)
        with self.sim.plan_lock:
            path, info = plan_joint_path(ak, q0, q_goal, self._others(arm), allow=allow)
        if path is None:
            raise SkillError(f"no collision-free path ({info.get('error', 'planning failed')})")
        m = self.mot
        traj = time_parameterize(path, m["vmax"], m["amax"], m["jmax"])
        info["duration_s"] = round(traj.duration, 2)
        return traj, info

    # ---------------------------------------------------------------- skills
    async def home(self, arm: str) -> dict:
        q_home = np.array(next(a["home"] for a in self.sim.cfg["arms"] if a["name"] == arm))
        traj, info = await asyncio.to_thread(self._plan_to_q, arm, q_home)
        dt = await self._run(arm, traj, label="home")
        return {"ok": True, "arm": arm, "plan": info, "elapsed_s": round(dt, 2)}

    async def move_joints(self, arm: str, q: list[float]) -> dict:
        ak = self._arm(arm)
        qg = ak.clip(np.array(q, dtype=float))
        traj, info = await asyncio.to_thread(self._plan_to_q, arm, qg)
        dt = await self._run(arm, traj, label="move_joints")
        return {"ok": True, "arm": arm, "plan": info, "elapsed_s": round(dt, 2)}

    async def move_to(self, arm: str, xyz: list[float], axis: list[float] | None = None, frame: str = "world") -> dict:
        """Collision-free move of the probe tip to a point (tool pointing along `axis`, default straight down)."""
        ak = self._arm(arm)
        p = np.array(xyz, dtype=float)
        if frame == "fixture":
            xy = self.fixture_to_world(p[0], p[1])
            p = np.array([xy[0], xy[1], p[2] / 1000 + self.sim.meta["fixture"]["top_z"]])
        ax = np.array(axis, dtype=float) if axis is not None else np.array([0, 0, -1.0])
        ax /= np.linalg.norm(ax)

        def plan():
            with self.sim.plan_lock:
                q0 = self.sim.arm_q(arm)
                r = ak.solve(p, ax, [q0], self._others(arm))
            if not r.ok:
                raise SkillError(f"target unreachable or in collision: {r.collision[:2]}")
            return self._plan_to_q(arm, r.q)

        traj, info = await asyncio.to_thread(plan)
        dt = await self._run(arm, traj, label="move_to")
        tcp, _ = self.sim.tcp(arm)
        return {"ok": True, "arm": arm, "tcp": tcp.round(4).tolist(), "plan": info, "elapsed_s": round(dt, 2)}

    async def move_relative(self, arm: str, dx: float = 0, dy: float = 0, dz: float = 0, speed: float = 0.03) -> dict:
        """Straight-line relative TCP move in world metres (tool orientation kept)."""
        ak = self._arm(arm)

        def plan():
            q0 = self.sim.arm_q(arm)
            with self.sim.plan_lock:
                p0, R0 = ak.fk(q0)
                goal = p0 + np.array([dx, dy, dz])
                near_board = min(p0[2], goal[2]) < self.sim.meta["board"]["top_z"] + self.mot["keepout_height"] + 0.005
                path, msg = cartesian_line(ak, q0, goal, R0[:, 2], self._others(arm), allow="probe" if near_board else "none")
            if path is None:
                raise SkillError(msg)
            return dense_path_trajectory(path, float(np.linalg.norm([dx, dy, dz])), speed)

        traj = await asyncio.to_thread(plan)
        dt = await self._run(arm, traj, label="move_relative")
        tcp, _ = self.sim.tcp(arm)
        return {"ok": True, "arm": arm, "tcp": tcp.round(4).tolist(), "elapsed_s": round(dt, 2)}

    async def probe(self, arm: str, x: float, y: float, frame: str = "fixture", label: str = "",
                    auto_yield: bool = True, height_mm: float = 0.0,
                    away_from: list[float] | None = None) -> dict:
        """Approach above (x,y), guarded descent along the probe axis until contact, press, hold.

        frame="fixture": x,y in mm on the fixture plate; frame="world": metres.
        auto_yield: if the other (idle) arm blocks every approach, retract + home it and retry once.
        height_mm: expected feature height above the board top (header pin ~8.5, test loop ~5, pad 0).
                   The probe axis is aimed through that point.
        away_from: the other probe's point (same frame): as a last resort the probe may lean away from it.
        """
        try:
            return await self._probe(arm, x, y, frame, label, height_mm, away_from)
        except SkillError as e:
            # never move an arm that is holding a contact (e.g. the ground probe during a measurement)
            blockers = [o for o in self.sim.ctrl if o != arm and f"{o}/" in str(e) and not self.sim.ctrl[o].traj
                        and not self.sim.probe_switch(o)]
            if not (auto_yield and blockers):
                raise
            for o in blockers:
                self.sim.log("skill", f"{o} yields for {arm}")
                try:
                    await self.retract(o)
                except SkillError:
                    pass
                await self.home(o)
            res = await self._probe(arm, x, y, frame, label, height_mm, away_from)
            res["yielded"] = blockers
            return res

    def _plan_probe(self, arm: str, xy: np.ndarray, height_mm: float, q0: np.ndarray,
                    others: dict[str, np.ndarray], away_xy: np.ndarray | None = None) -> dict:
        """Pure planning (no motion): approach pose + guarded descent line for probing world point xy."""
        ak = self._arm(arm)
        m = self.mot
        top = self.sim.meta["board"]["top_z"]
        c = np.array([xy[0], xy[1], top + max(0.0, height_mm) / 1000])
        base_xy = np.array(next(a["base"] for a in self.sim.cfg["arms"] if a["name"] == arm)[:2])
        h = m["keepout_height"] + m["approach_clearance"]
        errors = []
        holder = self.sim.cfg["gripper"].get("style") == "holder"
        cone = m["max_tilt_deg"]
        down = np.array([0.0, 0.0, -1.0])
        # Probe axis = anything inside a `cone` around straight down: straight down if it fits, else let the
        # IK pick the axis freely inside the cone, else a few fixed directions on the cone rim.
        cands = [(down, 0.0), (down, max(0.0, cone - 1.0))] + \
            [(a, 0.0) for a in tilted_axes(base_xy, xy, cone, steps=1, away_xy=away_xy)[1:]]
        if away_xy is not None and np.linalg.norm(away_xy - xy) < 0.06:
            # the other probe sits close: lean the wrist away from it first (rim of the cone), the two arms
            # then come in from opposite sides; straight down only if that fails
            a = (away_xy - xy) / (np.linalg.norm(away_xy - xy) + 1e-9)
            t = math.radians(cone)
            lean = [(np.array([a[0] * math.sin(t * f), a[1] * math.sin(t * f), -math.cos(t * f)]), 0.0) for f in (1.0, 0.5)]
            cands = lean + cands
        side_pref = None
        if not holder:
            # Turn a jaw-held carrier's key side away from the other arm's work zone.
            out = np.r_[(base_xy - xy) / (np.linalg.norm(base_xy - xy) + 1e-9), 0.8]
            side_pref = out / np.linalg.norm(out)
        # With the long probe, limit travel to the expected feature height plus overtravel.
        plunge = m["overtravel"] + (0.0 if holder else c[2] - top)
        comp = self.sim.cfg["gripper"]["compliance"]
        f_probe = comp["preload_n"] + comp["rate_n_per_mm"] * (comp["switch_at"] + comp["press"]) * 1000
        for ax0, cone_deg in cands:
            with self.sim.plan_lock:
                # 1) approach pose above the point; with a cone the IK also chooses the axis
                r = ak.solve(c - ax0 * (h / -ax0[2]), ax0, [q0], others, allow="none", n_random=6,
                             side_pref=side_pref, cone_deg=cone_deg)
                label = "cone" if cone_deg else f"{math.degrees(math.acos(-ax0[2])):.0f}deg"
                if not r.ok:
                    errors.append(f"{label}: approach {r.collision[:1]}")
                    continue
                ax = ak.fk(r.q)[1][:, 2].copy()
                if math.degrees(math.acos(min(1.0, -ax[2]))) > cone + 1.0:
                    errors.append(f"{label}: axis outside the cone")
                    continue
                cos_t = -ax[2]
                tilt = math.degrees(math.acos(min(1.0, cos_t)))
                # 2) re-aim the approach so the descent line along that axis goes through the point
                approach = c - ax * (h / cos_t)
                end = c + ax * (plunge / cos_t)
                r2 = ak.solve(approach, ax, [r.q], others, allow="none", n_random=0, side_pref=side_pref)
                if not r2.ok:
                    errors.append(f"{label}: approach {r2.collision[:1]}")
                    continue
                line, msg = cartesian_line(ak, r2.q, end, ax, others, allow="probe")
                if line is None and holder:
                    # Near the bases, the elbow posture picked at clearance height can fold into a
                    # link along the descent. Try the same line from a collision-free low pose.
                    low = ak.solve(end, ax, [r2.q, q0], others, allow="probe", n_random=6)
                    if low.ok:
                        back, _ = cartesian_line(ak, low.q, approach, ax, others, allow="probe")
                        if back is not None and not ak.in_collision(back[-1], others):
                            line = back[::-1]
                if line is None:
                    errors.append(f"{label}: descent {msg}")
                    continue
                # servos are springs: the arm gives way along the probe (info only, the guard handles it)
                axial = abs(float(ax @ ak.deflection(line[0], -ax * f_probe, m["servo_kp"])))
            return {"q_approach": line[0], "line": line, "approach": approach, "end": end, "axis": ax, "c": c,
                    "info": {"tilt_deg": round(tilt, 1),
                             "axial_comp_mm": round(axial * 1000, 2)}}
        raise SkillError("no feasible probe approach: " + "; ".join(errors[-3:]))

    async def check_pair(self, signal: dict, references: list[dict], frame: str = "fixture") -> dict:
        """Planning only: which reference point lets BOTH probes reach? signal/references: {x, y, height_mm, id?}.
        Tries every reference with the black probe down first (red around it), then with the red probe first (black
        around it): one arm can block the other's approach in one order but not in the reverse.
        Returns the first feasible reference and order ("reference_first" | "signal_first")."""
        sig_arm, ref_arm = self.sim.role_arm["signal"], self.sim.role_arm["reference"]
        home = {a["name"]: np.array(a["home"]) for a in self.sim.cfg["arms"]}
        to_w = (lambda p: self.fixture_to_world(p["x"], p["y"])) if frame == "fixture" else (lambda p: np.array([p["x"], p["y"]]))

        def pair(first: str, p1: dict, q1: np.ndarray, second: str, p2: dict) -> tuple[dict, dict]:
            a = self._plan_probe(first, to_w(p1), p1.get("height_mm", 0.0), q1, {second: home[second]}, away_xy=to_w(p2))
            # the first arm as it will stand: the guarded descent ends close to the end of its line (the needle
            # compresses into the holder and the arm presses on), not at the first touch
            b = self._plan_probe(second, to_w(p2), p2.get("height_mm", 0.0), home[second], {first: a["line"][-1]},
                                 away_xy=to_w(p1))
            return a, b

        def run():
            tried = []
            for order in ("reference_first", "signal_first"):
                for ref in references:
                    try:
                        if order == "reference_first":
                            pr, ps = pair(ref_arm, ref, self.sim.arm_q(ref_arm), sig_arm, signal)
                        else:
                            ps, pr = pair(sig_arm, signal, home[sig_arm], ref_arm, ref)
                        return {"ok": True, "reference": ref.get("id"), "order": order, "tried": tried,
                                "reference_tilt": pr["info"]["tilt_deg"], "signal_tilt": ps["info"]["tilt_deg"]}
                    except SkillError as e:
                        tried.append({"id": ref.get("id"), "order": order, "error": str(e)[:160]})
            return {"ok": False, "reference": None, "order": None, "tried": tried}

        return await asyncio.to_thread(run)

    async def _hold_force(self, arm: str, axis: np.ndarray, tries: int = 3) -> None:
        """Keep the sprung collet compressed (contact force) - the arm relaxes a little after stopping."""
        ak = self._arm(arm)
        comp = self.sim.cfg["gripper"]["compliance"]
        target = comp["switch_at"] + 0.5 * comp["press"]
        for _ in range(tries):
            await asyncio.sleep(0.25)
            x = self.sim.probe_compression(arm)
            if x >= target or x >= 0.8 * comp["travel"]:
                return
            step = min(0.0015, target - x + 0.0003)

            def plan():
                q0 = self.sim.arm_q(arm)
                with self.sim.plan_lock:
                    p0, _ = ak.fk(q0)
                    line, msg = cartesian_line(ak, q0, p0 + axis * step, axis, self._others(arm), allow="probe")
                return None if line is None else dense_path_trajectory(line, step, 0.01)

            traj = await asyncio.to_thread(plan)
            if traj is None:
                return
            await self._run(arm, traj, label="hold force")

    async def _probe(self, arm: str, x: float, y: float, frame: str, label: str, height_mm: float = 0.0,
                     away_from: list[float] | None = None) -> dict:
        m = self.mot
        to_w = (lambda a, b: self.fixture_to_world(a, b)) if frame == "fixture" else (lambda a, b: np.array([a, b], dtype=float))
        xy = to_w(x, y)
        away = to_w(*away_from) if away_from is not None else None
        top = self.sim.meta["board"]["top_z"]

        def plan():
            pr = self._plan_probe(arm, xy, height_mm, self.sim.arm_q(arm), self._others(arm), away_xy=away)
            traj_a, info = self._plan_to_q(arm, pr["q_approach"])
            # two-speed guarded descent: fast through free air, creep over the last `descent_slow_zone` before
            # the expected contact (the guard is armed the whole way, so an unexpectedly tall part still stops it)
            L_contact = float(np.linalg.norm(pr["c"] - pr["approach"]))
            traj_d = dense_path_trajectory(pr["line"], float(np.linalg.norm(pr["end"] - pr["approach"])), m["descent_speed"],
                                           fast_until=L_contact - m.get("descent_slow_zone", 0.006),
                                           v_fast=m.get("descent_fast_speed"))
            info.update(pr["info"])
            self._last_axis = pr["axis"]
            return traj_a, traj_d, pr["line"], info, pr["approach"]

        traj_a, traj_d, line, info, approach = await asyncio.to_thread(plan)
        t_app = await self._run(arm, traj_a, label=f"probe:{label} approach")
        press = self.sim.cfg["gripper"]["compliance"]["press"] + info.get("axial_comp_mm", 0) / 1000
        guard = Guard(arm=arm, press_time=press / m["descent_speed"])
        t_desc = await self._run(arm, traj_d, guard=guard, label=f"probe:{label} descend")
        if guard.triggered_at is not None:
            await self._hold_force(arm, self._last_axis)
        contact = {"touching": False}
        for _ in range(8):  # contact can flicker while the servo settles -> sample a few times
            await asyncio.sleep(0.04)
            c_now = self.sim.tip_contacts()[arm]
            if c_now["touching"]:
                contact = c_now
                if c_now["pad"]:
                    break
        tcp, R = self.sim.tcp(arm)
        fx, fy = self.world_to_fixture(tcp[0], tcp[1])
        res = {
            "ok": guard.triggered_at is not None or self.sim.mode == "real",
            "arm": arm, "target_fixture_mm": [round(x, 2), round(y, 2)] if frame == "fixture" else None,
            "tcp": tcp.round(4).tolist(), "tcp_fixture_mm": [round(fx, 2), round(fy, 2)],
            "touched": self._touched(guard), "plan": info,
            "elapsed_s": round(t_app + t_desc, 2),
            "contact_height_mm": round((tcp[2] - top) * 1000, 2),
            "probe": self.sim.probe_state(arm),
        }
        if self.sim.mode == "sim":
            res["sim_truth"] = contact  # ground truth for debugging (hidden from the AI)
        if guard.triggered_at is None:
            res["warning"] = ("real arm: no contact sensor, the needle went to the planned press depth - confirm with the "
                              "reading (a floating DMM = no contact)" if self.sim.mode == "real"
                              else "contact switch did not trip during the guarded descent")
        return res

    def _touched(self, guard) -> bool:
        """Contact switch tripped. Real mode: the arms have no contact sensor (servo-load sensing is a TODO), so a
        descent that ran to its planned press depth counts as touching; the reading confirms it (floating = miss)."""
        return guard.triggered_at is not None or self.sim.mode == "real"

    async def reseat(self, arm: str, dx_mm: float = 0.0, dy_mm: float = 0.0, lift_mm: float = 1.5) -> dict:
        """Scrub for a better contact: lift a little along the probe axis, shift in the board plane (fixture mm
        directions = world x/y), guarded descent again. Used when the reading says 'open input'."""
        ak = self._arm(arm)
        m = self.mot

        def plan():
            q0 = self.sim.arm_q(arm)
            others = self._others(arm)
            with self.sim.plan_lock:
                p0, R0 = ak.fk(q0)
                ax = R0[:, 2]
                up = p0 - ax * (lift_mm / 1000)
                ca = math.radians(self.sim.cfg["fixture"]["yaw_deg"])
                d = np.array([dx_mm * math.cos(ca) - dy_mm * math.sin(ca), dx_mm * math.sin(ca) + dy_mm * math.cos(ca), 0]) / 1000
                line1, msg = cartesian_line(ak, q0, up + d, ax, others, allow="probe")
                if line1 is None:
                    raise SkillError(f"reseat lift: {msg}")
                end = up + d + ax * ((lift_mm / 1000 + m["overtravel"]) / max(0.3, -ax[2]))
                line2, msg = cartesian_line(ak, line1[-1], end, ax, others, allow="probe")
                if line2 is None:
                    raise SkillError(f"reseat descent: {msg}")
            t1 = dense_path_trajectory(line1, float(np.linalg.norm(d)) + lift_mm / 1000, 0.01)
            t2 = dense_path_trajectory(line2, float(np.linalg.norm(end - up - d)), m["descent_speed"])
            return t1, t2

        t1, t2 = await asyncio.to_thread(plan)
        await self._run(arm, t1, label="reseat lift")
        guard = Guard(arm=arm, press_time=self.sim.cfg["gripper"]["compliance"]["press"] / m["descent_speed"])
        await self._run(arm, t2, guard=guard, label="reseat descend")
        if guard.triggered_at is not None:
            q = self.sim.arm_q(arm)
            with self.sim.plan_lock:
                _, R = ak.fk(q)
            await self._hold_force(arm, R[:, 2])
        await asyncio.sleep(0.15)
        res = {"ok": True, "arm": arm, "touched": self._touched(guard), "probe": self.sim.probe_state(arm)}
        if self.sim.mode == "sim":
            res["sim_truth"] = self.sim.tip_contacts()[arm]
        return res

    async def retract(self, arm: str, distance: float | None = None) -> dict:
        """Back out along the probe axis to above the keep-out box."""
        ak = self._arm(arm)
        m = self.mot

        def plan():
            q0 = self.sim.arm_q(arm)
            with self.sim.plan_lock:
                p0, R0 = ak.fk(q0)
                ax = R0[:, 2]
                top = self.sim.meta["board"]["top_z"]
                need = (top + m["keepout_height"] + m["approach_clearance"]) - p0[2]
                if distance is None and need <= 0:
                    return None   # already above the keep-out box: nothing to do
                dist = distance if distance is not None else max(0.01, need / max(0.3, -ax[2]))
                goal = p0 - ax * dist
                path, msg = cartesian_line(ak, q0, goal, ax, self._others(arm), allow="probe")
            if path is None:
                raise SkillError(msg)
            return dense_path_trajectory(path, dist, m.get("retract_speed", 0.05), a_cart=0.4, j_cart=4.0)

        traj = await asyncio.to_thread(plan)
        if traj is None:
            return {"ok": True, "arm": arm, "elapsed_s": 0.0, "note": "already clear"}
        dt = await self._run(arm, traj, label="retract")
        return {"ok": True, "arm": arm, "elapsed_s": round(dt, 2)}

    async def probe_pad(self, arm: str, pad_id: str) -> dict:
        """Debug/sim helper: probe a pad by its id using the known board layout (ground truth)."""
        pad = next((p for p in self.sim.board["pads"] if p["id"] == pad_id), None)
        if pad is None:
            raise SkillError(f"unknown pad {pad_id}")
        bm = self.sim.meta["board"]
        W, H = bm["size"]
        lx, ly = (pad["pos"][0] - W / 2) / 1000, (pad["pos"][1] - H / 2) / 1000
        a = math.radians(bm["pose"]["yaw_deg"])
        wx = bm["pose"]["pos"][0] + lx * math.cos(a) - ly * math.sin(a)
        wy = bm["pose"]["pos"][1] + lx * math.sin(a) + ly * math.cos(a)
        return await self.probe(arm, wx, wy, frame="world", label=pad_id, height_mm=pad["z"])
