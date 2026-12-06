"""Where does each real arm stand? Teach it by touching known desk points with the needle, then fit.

Idea and numbers from robot/ (kiara-norma-core: kiara/markers/teach.py, Grid.fit_arm): put the tool tip on marker
centres / chessboard corners, record the arm's own reading, fit the rigid transform + the base servo's yaw scale
(the calibrated base arc is shorter than the model's range, so every bearing reads k times too large; k = 1.074 there).
Here the arm's reading is our own FK of the measured joints (the twin is the same URDF + the probe holder), so the fit
gives the arm base pose straight in the world/fixture frame, which is what planning and the AI's fixture-mm targets use.

Targets: ArUco marker centres + chessboard inner corners from the bench's fixture layout (top-camera calibration,
sim/config/topcam_<bench>.json, overrides it). Results: sim/config/armcal_<bench>.json, applied on bench load
(arms[].base, yaw_deg, yaw_scale). Works in sim mode too (jog the twin's needle onto a target and record).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import mujoco
import numpy as np
import yaml

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
KIARA_GRID = Path(__file__).resolve().parents[2] / "robot/calibration/table_grid.yaml"
YAW_SCALES = np.round(np.arange(0.85, 1.2001, 0.002), 3)
YAW_MIN_SAMPLES = 5
MAX_RMS_MM, MAX_WORST_MM = 8.0, 15.0


def cal_path(bench_id: str) -> Path:
    return CONFIG_DIR / f"armcal_{bench_id}.json"


def apply_armcal(cfg: dict) -> dict:
    """bench config + sim/config/armcal_<bench>.json -> taught arm base poses and base yaw scales."""
    p = cal_path(cfg.get("bench", {}).get("id", ""))
    if (cfg.get("real") or {}).get("driver") == "pinpipe":   # the pin pipeline's own per-arm calibration wins
        from .pinpipe_bridge import twin_bases  # noqa: PLC0415
        cal = {n: {**b, "source": f"pinpipe {b['robot']}"} for n, b in twin_bases(cfg).items()}
        if cal:
            p = None
    if p is not None:
        if not p.exists():
            return cfg
        cal = json.loads(p.read_text())
    arms = []
    for a in cfg["arms"]:
        c = cal.get(a["name"])
        arms.append({**a, "base": c["base"], "yaw_deg": c["yaw_deg"], "yaw_scale": c.get("yaw_scale", 1.0),
                     "taught": {k: c[k] for k in ("time", "rms_mm", "max_mm", "n", "source") if k in c},
                     **{k: c[k] for k in ("base_rot", "tool_fit") if k in c}} if c else a)
    return {**cfg, "arms": arms}


def _rot2(deg: float) -> np.ndarray:
    a = math.radians(deg)
    return np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])


def fixture_to_world(cfg: dict, xy_m) -> np.ndarray:
    fx = cfg["fixture"]
    return np.asarray(fx["pos"][:2], float) + _rot2(fx["yaw_deg"]) @ np.asarray(xy_m, float)


def targets(cfg: dict, top_z: float) -> list[dict]:
    """Touch targets: marker centres, then a spread of chessboard inner corners (world m + fixture mm)."""
    fx = cfg["fixture"]
    out = []
    for mk in fx.get("markers") or []:
        out.append({"id": f"m{mk['id']}", "label": f"marker {mk['id']} centre", "fixture": list(mk["center"])})
    ch = fx.get("checker")
    if ch:
        nx, ny = ch["squares"][0] - 1, ch["squares"][1] - 1   # inner corners along x / y
        s = ch["square"]
        R = _rot2(ch.get("rot_deg", 0))
        for i in sorted({0, nx // 2, nx - 1}):
            for j in sorted({0, ny // 2, ny - 1}):
                local = np.array([(i - (nx - 1) / 2) * s, (j - (ny - 1) / 2) * s])
                out.append({"id": f"c{i}{j}", "label": f"chessboard corner {i},{j}",
                            "fixture": (np.asarray(ch["center"], float) + R @ local).tolist()})
    for t in out:
        t["world"] = [*fixture_to_world(cfg, t["fixture"]).tolist(), top_z]
        t["fixture_mm"] = [round(v * 1000, 1) for v in t["fixture"]]
    return out


def _rigid2d(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """R, t with dst ~ R src + t (2D Kabsch, no reflection)."""
    cs, cd = src.mean(0), dst.mean(0)
    U, _, Vt = np.linalg.svd((src - cs).T @ (dst - cd))
    D = np.diag([1, np.sign(np.linalg.det(Vt.T @ U.T))])
    R = Vt.T @ D @ U.T
    return R, cd - R @ cs


class ArmCal:
    def __init__(self, sim):
        self.sim = sim
        self.samples: dict[str, list[dict]] = {}
        self.last_fit: dict[str, dict] = {}

    # ---------------------------------------------------------------- helpers
    def bench(self) -> str:
        return self.sim.cfg["bench"]["id"]

    def targets(self) -> list[dict]:
        return targets(self.sim.cfg, float(self.sim.meta["fixture"]["top_z"]))

    def _yaw_scale_now(self, arm: str) -> float:
        hw = self.sim.hw
        link = getattr(hw, "links", {}).get(arm) if hw is not None else None
        return link.yaw_scale if link is not None else float(next(a for a in self.sim.cfg["arms"] if a["name"] == arm).get("yaw_scale", 1.0))

    def _q_now(self, arm: str) -> tuple[np.ndarray, str]:
        if self.sim.driven(arm) and hasattr(self.sim.hw, "measured"):
            q = self.sim.hw.measured().get(arm)
            if q is None:
                raise RuntimeError(f"{arm}: no measured joints from the Station")
            return np.asarray(q), "measured"
        return self.sim.arm_q(arm), "twin"

    def _tip_in_base(self, arm: str, qs: np.ndarray) -> np.ndarray:
        """Needle point in the arm's base frame for each joint vector (planning copy, restored afterwards)."""
        ak = self.sim.planning.arms[arm]
        with self.sim.plan_lock:
            keep = ak.read()
            try:
                pos, R = ak.base_pose()
                out = [R.T @ (ak.fk(q)[0] - pos) for q in qs]
            finally:
                ak.write(keep)
                mujoco.mj_kinematics(ak.pl.model, ak.pl.data)
        return np.array(out)

    # ---------------------------------------------------------------- teaching
    def record(self, arm: str, target: str) -> dict:
        t = next((t for t in self.targets() if t["id"] == target), None)
        if t is None:
            raise ValueError(f"unknown target {target}")
        q, src = self._q_now(arm)
        k0 = self._yaw_scale_now(arm)
        raw = q.copy()
        raw[0] *= k0   # the bridge's reading before any yaw scale: refit can choose a new one
        s = [x for x in self.samples.setdefault(arm, []) if x["target"] != target]
        s.append({"target": target, "world": t["world"], "q_raw": raw.tolist(), "source": src,
                  "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        self.samples[arm] = s
        return self.status(arm)

    def remove(self, arm: str, target: str | None = None) -> dict:
        self.samples[arm] = [x for x in self.samples.get(arm, []) if target and x["target"] != target]
        return self.status(arm)

    def fit(self, arm: str) -> dict:
        s = self.samples.get(arm, [])
        if len(s) < 2:
            raise ValueError("touch at least 2 points (3+ for a checked fit, 5+ also fits the base yaw scale)")
        world = np.array([x["world"] for x in s], float)
        raw = np.array([x["q_raw"] for x in s], float)
        base_pos, base_R = self._base_now(arm)
        best = None
        for k in (YAW_SCALES if len(s) >= YAW_MIN_SAMPLES else (1.0,)):
            q = raw.copy()
            q[:, 0] /= k
            pb = self._tip_in_base(arm, q)
            R, t = _rigid2d(pb[:, :2], world[:, :2])
            tz = float(np.mean(world[:, 2] - pb[:, 2]))
            pred = np.c_[(R @ pb[:, :2].T).T + t, pb[:, 2] + tz]
            res = np.linalg.norm(pred - world, axis=1) * 1000
            if best is None or (res ** 2).sum() < (best["res"] ** 2).sum():
                best = {"k": float(k), "R": R, "t": t, "tz": tz, "res": res}
        yaw = math.degrees(math.atan2(best["R"][1, 0], best["R"][0, 0]))
        res = best["res"]
        old_yaw = math.degrees(math.atan2(base_R[1, 0], base_R[0, 0]))
        fit = {"arm": arm, "n": len(s), "model": "rigid + yaw scale" if len(s) >= YAW_MIN_SAMPLES else "rigid",
               "base": [round(float(best["t"][0]), 4), round(float(best["t"][1]), 4), round(best["tz"], 4)],
               "yaw_deg": round(yaw, 2), "yaw_scale": round(best["k"], 3),
               "rms_mm": round(float(np.sqrt((res ** 2).mean())), 2), "max_mm": round(float(res.max()), 2),
               "residual_mm": {x["target"]: round(float(r), 1) for x, r in zip(s, res)},
               "moved_mm": round(float(np.linalg.norm(best["t"] - base_pos[:2]) * 1000), 1),
               "turned_deg": round((yaw - old_yaw + 180) % 360 - 180, 2), "source": "touch"}
        fit["ok"] = len(s) >= 3 and fit["rms_mm"] <= MAX_RMS_MM and fit["max_mm"] <= MAX_WORST_MM
        self.last_fit[arm] = fit
        return fit

    def _base_now(self, arm: str) -> tuple[np.ndarray, np.ndarray]:
        with self.sim.plan_lock:
            return self.sim.planning.arms[arm].base_pose()

    def install(self, arm: str, fit: dict | None = None, force: bool = False) -> dict:
        fit = fit or self.last_fit.get(arm)
        if not fit:
            raise ValueError("fit first")
        if not fit.get("ok") and not force:
            raise ValueError(f"fit not good enough (rms {fit['rms_mm']} mm, worst {fit['max_mm']} mm, n {fit['n']}); "
                             f"redo the worst touches or install anyway with force")
        p = cal_path(self.bench())
        cal = json.loads(p.read_text()) if p.exists() else {}
        cal[arm] = {k: fit[k] for k in ("base", "yaw_deg", "yaw_scale", "rms_mm", "max_mm", "n", "source") if k in fit}
        cal[arm]["time"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        cal[arm]["samples"] = self.samples.get(arm, [])
        p.write_text(json.dumps(cal, indent=1))
        self.sim.apply_arm_calibration()
        return {"installed": cal[arm], "file": str(p.relative_to(CONFIG_DIR.parents[1]))}

    def reset(self, arm: str) -> dict:
        """Forget the taught pose of this arm (back to the bench yaml)."""
        p = cal_path(self.bench())
        if p.exists():
            cal = json.loads(p.read_text())
            cal.pop(arm, None)
            p.write_text(json.dumps(cal, indent=1)) if cal else p.unlink()
        self.sim.apply_arm_calibration()
        return self.status(arm)

    def status(self, arm: str) -> dict:
        a = next(a for a in self.sim.cfg["arms"] if a["name"] == arm)
        return {"arm": arm, "samples": [{"target": x["target"], "source": x["source"], "time": x["time"]} for x in self.samples.get(arm, [])],
                "base": a["base"], "yaw_deg": a["yaw_deg"], "yaw_scale": a.get("yaw_scale", 1.0), "taught": a.get("taught"),
                "fit": self.last_fit.get(arm), "kiara": KIARA_GRID.exists()}

    # ---------------------------------------------------------------- import robot/ (kiara) taught fit
    def from_kiara(self, arm: str) -> dict:
        """The base pose the kiara console taught (robot/calibration/table_grid.yaml: marker grid -> arm), moved into
        our world through the shared ArUco markers 0 and 1. Their arm frame: origin on the base yaw axis at table
        level, X = the way the arm faces at its zero pose (URDF +y). Valid while that arm's base hasn't moved."""
        g = yaml.safe_load(KIARA_GRID.read_text())
        reg = g.get("registration")
        if not reg:
            raise ValueError("robot/calibration/table_grid.yaml has no registration (teach + fit in the kiara console first)")
        mk = {m["id"]: np.asarray(m["center"], float) for m in self.sim.cfg["fixture"].get("markers") or []}
        if 0 not in mk or 1 not in mk:
            raise ValueError("the bench fixture needs ArUco markers 0 and 1 (the kiara grid is anchored on them)")
        gm = {int(k): np.asarray(v["center"], float) for k, v in g["markers"].items()}
        # grid -> fixture: origin marker 0, +X towards marker 1 (rotation only, both are metric)
        d = mk[1] - mk[0]
        phi = math.degrees(math.atan2(d[1], d[0]))
        Rg = _rot2(phi)
        check = {i: round(float(np.linalg.norm(mk[0] + Rg @ gm[i] - mk[i]) * 1000), 1) for i in gm if i in mk}
        R, t = np.asarray(reg["R"], float), np.asarray(reg["t"], float)   # x_arm = R x_grid + t
        axis_grid = R.T @ -t                    # arm origin (base yaw axis) in the grid
        fwd_grid = R.T @ np.array([1.0, 0.0])   # arm +X in the grid
        fx = self.sim.cfg["fixture"]
        axis_w = fixture_to_world(self.sim.cfg, mk[0] + Rg @ axis_grid)
        fwd_w = _rot2(fx["yaw_deg"]) @ Rg @ fwd_grid
        yaw = math.degrees(math.atan2(fwd_w[1], fwd_w[0])) - 90.0   # our base body: URDF +y = forward
        off = self._yaw_axis_offset(arm)            # yaw axis in the base body frame (URDF: 0.0425 ahead)
        base_xy = axis_w - _rot2(yaw) @ off
        top = float(self.sim.meta["fixture"]["top_z"])
        pos, Rb = self._base_now(arm)
        old_yaw = math.degrees(math.atan2(Rb[1, 0], Rb[0, 0]))
        fit = {"arm": arm, "n": reg.get("n_samples"), "model": f"kiara {reg.get('model')}",
               "base": [round(float(base_xy[0]), 4), round(float(base_xy[1]), 4), round(top, 4)],
               "yaw_deg": round((yaw + 180) % 360 - 180, 2), "yaw_scale": round(float(reg.get("yaw_scale", 1.0)), 3),
               "rms_mm": round(float(np.sqrt(np.mean(np.square(reg.get("residual_mm") or [0])))), 2),
               "max_mm": round(float(max(reg.get("residual_mm") or [0])), 2), "marker_check_mm": check,
               "moved_mm": round(float(np.linalg.norm(base_xy - pos[:2]) * 1000), 1),
               "turned_deg": round(((yaw - old_yaw) + 180) % 360 - 180, 2), "source": "kiara table_grid.yaml"}
        fit["ok"] = max(check.values() or [0]) < 15
        self.last_fit[arm] = fit
        return fit

    def _yaw_axis_offset(self, arm: str) -> np.ndarray:
        m, d = self.sim.planning.model, self.sim.planning.data
        with self.sim.plan_lock:
            mujoco.mj_kinematics(m, d)
            jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{arm}/rev_motor_01")
            pos, R = self.sim.planning.arms[arm].base_pose()
            return (R.T @ (d.xanchor[jid] - pos))[:2].copy()
