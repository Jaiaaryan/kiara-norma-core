"""Build the MuJoCo scene (MJCF XML) for the test bench + metadata for the web frontend.

Scene inputs: config/*.yaml + boards/*.json + robots/elrobot/elrobot_raw.xml.
Collision bitmasks:
  ENV   contype=1 conaffinity=0   (table, instruments, fixture, PCB, pads, arm base + motor 1 = static)
  ARM   contype=2 conaffinity=7   (arm links + probe tools; collide with ENV + other arms + cables)
  CABLE contype=4 conaffinity=5   (cables collide with ENV, arms and other cables; the end of each lead is
                                   excluded from its own probe/holder, which it is attached to)
  KEEPOUT contype=8 conaffinity=0 (planning-only PCB keep-out box; arms get bit 8 in the planning model)
"""
from __future__ import annotations

import copy
import json
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import mujoco
import numpy as np
import yaml

from .boards import load_board

SIM_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SIM_ROOT.parent
MESH_DIR = REPO_ROOT / "public/models/elrobot"
RAW_ROBOT = SIM_ROOT / "robots/elrobot/elrobot_raw.xml"
CONFIG_DIR = SIM_ROOT / "config"
CONFIG = CONFIG_DIR / "bench.yaml"
DEFAULT_BENCH = "hackathon"

ENV = dict(contype="1", conaffinity="0")
ARM = dict(contype="2", conaffinity="7")
CABLE = dict(contype="4", conaffinity="5")
NOCOL = dict(contype="0", conaffinity="0")

ARM_JOINTS = [f"rev_motor_0{i}" for i in range(1, 8)]
GRIPPER_JOINTS = {"rev_motor_08", "rev_motor_08_1", "rev_motor_08_2"}
GRIPPER_BODY = "Gripper_Base_v1_1"
JAWS = {"Gripper_Jaw_01_v1_1": "Probe_Jaw_01", "Gripper_Jaw_02_v1_1": "Probe_Jaw_02"}   # stock -> printed V-jaws
CARRIERS = ["Probe_Carrier"]
PRINT_RGBA = "0.96 0.77 0.09 1"   # yellow PETG carriers
HOLDER_RGBA = "0.45 0.24 0.68 1"  # purple PLA probe holders (hackathon rig)
JAW_RGBA = "0.17 0.17 0.18 1"     # black PETG jaws


def load_config(path: Path = CONFIG) -> dict:
    cfg = yaml.safe_load(path.read_text())
    if source := cfg.get("robot_setup"):
        rig = yaml.safe_load(path.with_name(source).read_text())
        for key in ("fixture", "board", "gripper", "tools", "motion"):
            cfg[key] = rig[key]
        # A shared model must still connect to the active bench's own physical devices.
        hardware = cfg.get("arm_hardware", {})
        cfg["arms"] = [{**arm, "hardware": hardware.get(arm["name"], {})} for arm in rig["arms"]]
    cfg.setdefault("bench", {"id": "lab", "name": "Lab bench", "description": ""})
    return cfg


def list_benches() -> list[dict]:
    """Bench profiles = yaml files in sim/config that carry a `bench: {id, name, description}` block."""
    out = []
    for p in sorted(CONFIG_DIR.glob("*.yaml")):
        d = yaml.safe_load(p.read_text()) or {}
        if isinstance(d, dict) and isinstance(d.get("bench"), dict) and ("arms" in d or "robot_setup" in d):
            out.append({**d["bench"], "file": p.name})
    out.sort(key=lambda b: b["id"] != DEFAULT_BENCH)
    return out


def load_bench(bench_id: str) -> dict:
    for b in list_benches():
        if b["id"] == bench_id:
            from .armcal import apply_armcal         # taught real-arm base poses, if any
            from .topcam import apply_calibration   # measured desk layout + real top-camera pose, if calibrated
            return apply_holder(apply_armcal(apply_calibration(load_config(CONFIG_DIR / b["file"]))))
    raise FileNotFoundError(f"unknown bench '{bench_id}' (have {[b['id'] for b in list_benches()]})")


def holder_path(bench_id: str) -> Path:
    return CONFIG_DIR / f"holder_{bench_id}.json"


def apply_holder(cfg: dict) -> dict:
    """Probe-holder mount offset saved in Settings (sim/config/holder_<bench>.json) overrides gripper.mount_offset_deg."""
    p = holder_path(cfg["bench"]["id"])
    if p.exists():
        cfg["gripper"] = {**cfg["gripper"], **{k: v for k, v in json.loads(p.read_text()).items() if k == "mount_offset_deg"}}
    return cfg


def f(v) -> str:
    if isinstance(v, (list, tuple, np.ndarray)):
        return " ".join(f"{float(x):.6g}" for x in v)
    return f"{float(v):.6g}"


def yaw_quat(deg: float) -> list[float]:
    a = math.radians(deg) / 2
    return [math.cos(a), 0, 0, math.sin(a)]


def rot2d(x, y, deg):
    a = math.radians(deg)
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def mat2quat(R: np.ndarray) -> np.ndarray:
    q = np.zeros(4)
    mujoco.mju_mat2Quat(q, np.asarray(R, dtype=float).reshape(9))
    return q


def rgba_hex(h: str, a: float = 1.0) -> str:
    h = h.lstrip("#")
    return " ".join(f"{int(h[i:i + 2], 16) / 255:.3f}" for i in (0, 2, 4)) + f" {a:g}"


@dataclass
class SceneBuild:
    xml: str
    meta: dict
    cfg: dict
    board: dict
    arm_names: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------------- robot

def _robot_tree(prefix: str, tool: dict, grip: dict, color: str | None = None) -> tuple[list[ET.Element], list[ET.Element]]:
    """Return (worldbody children with prefixed names, asset meshes). Stock jaws -> printed probe jaws, closed
    onto the probe carrier (the jaw slide joints are removed = the gripper servo holds them clamped)."""
    root = ET.parse(RAW_ROBOT).getroot()
    stock = grip.get("style") == "stock"          # stock gripper pinching a plain multimeter probe
    holder = grip.get("style") == "holder"        # printed probe holder on the motor-7 horn (no gripper at all)
    stock = stock or holder                       # holder: keep stock meshes, the gripper parts get stripped below
    jaws = {} if stock else JAWS
    link_rgba = rgba_hex(color) if color else "0.86 0.87 0.88 1"
    jaw_rgba = link_rgba if stock else JAW_RGBA
    jaw_meshes = set(JAWS) if stock else set(JAWS.values())
    assets = []
    for m in root.find("asset"):
        m = copy.deepcopy(m)
        if m.get("name") in jaws:
            new = JAWS[m.get("name")]
            m.set("name", new)
            m.set("file", f"{new}.stl")
        assets.append(m)
    if holder:
        assets.append(ET.Element("mesh", name=grip["mesh"], content_type="model/stl", file=f"{grip['mesh']}.stl",
                                 scale="0.001 0.001 0.001"))
    for c in CARRIERS:
        assets.append(ET.Element("mesh", name=c, content_type="model/stl", file=f"{c}.stl", scale="0.001 0.001 0.001"))
    wb = copy.deepcopy(root.find("worldbody"))

    def walk(el: ET.Element, depth: int, in_body: bool):
        for child in list(el):
            if child.tag == "geom":
                if child.get("group") == "1":  # visual duplicate of the collision mesh -> drop
                    el.remove(child)
                    continue
                mesh = jaws.get(child.get("mesh", ""), child.get("mesh", ""))
                child.set("mesh", mesh)
                child.set("name", f"{prefix}{mesh}")
                is_servo = mesh.startswith("ST3215")
                child.set("rgba", "0.08 0.08 0.09 1" if is_servo else jaw_rgba if mesh in jaw_meshes else link_rgba)
                attrs = ARM if in_body else ENV  # static base + motor 1: an obstacle for cables + the other arm
                for k, v in attrs.items():
                    child.set(k, v)
            elif child.tag == "joint":
                if child.get("name") in GRIPPER_JOINTS:
                    if child.get("name") != "rev_motor_08":
                        # clamp the jaw: move its body along the slide axis by the closing stroke
                        ax = np.array([float(x) for x in child.get("axis").split()])
                        lo, hi = (float(x) for x in child.get("range").split())
                        q = grip.get("jaw_stroke", 0.0) * (1 if hi > 0 else -1)
                        pos = np.array([float(x) for x in el.get("pos", "0 0 0").split()])
                        el.set("pos", f(pos + ax * q))
                    el.remove(child)
                    continue
                child.set("name", f"{prefix}{child.get('name')}")
            elif child.tag == "body":
                name = child.get("name")
                child.set("name", f"{prefix}{name}")
                child.set("gravcomp", "1")
                walk(child, depth + 1, True)
                if name == GRIPPER_BODY:
                    (_add_holder if holder else _add_tool)(child, prefix, tool, grip)
            elif child.tag == "frame":
                walk(child, depth, in_body)

    walk(wb, 0, False)
    return list(wb), assets


def _add_tool(gb: ET.Element, prefix: str, tool: dict, grip: dict):
    """Probe carrier clamped in the V-jaws + sprung needle probe (gripper-base frame, +y = probe axis)."""
    x = grip["axis_x"]
    tip = grip["tip_y"]
    comp = grip["compliance"]
    stock = grip.get("style") == "stock"
    if not stock:
        # printed carrier: mesh for the looks, primitives for collision
        ET.SubElement(gb, "geom", name=f"{prefix}tool_carrier", type="mesh", mesh=tool["carrier"], rgba=PRINT_RGBA,
                      group="1", **NOCOL)
        r = grip["carrier_d"] / 2
        for i, (rad, y0, y1) in enumerate([(r + 0.0015, 0.060, 0.101), (0.013, 0.101, 0.105), (0.0075, 0.105, 0.111)]):
            ET.SubElement(gb, "geom", name=f"{prefix}col_carrier{i}", type="cylinder", size=f(rad),
                          fromto=f([x, y0, 0, x, y1, 0]), group="3", rgba="1 1 0 0.3", **ARM)
        ET.SubElement(gb, "geom", name=f"{prefix}col_cable_boss", type="box", size="0.005 0.006 0.006",
                      pos=f([x, 0.066, -0.010]), group="3", rgba="1 1 0 0.3", **ARM)
    # probe in its sprung collet: slides back (-y) into the carrier when the tip touches something
    k = comp["rate_n_per_mm"] * 1000.0
    pb = ET.SubElement(gb, "body", name=f"{prefix}probe", pos=f([x, 0, 0]), gravcomp="1")
    ET.SubElement(pb, "inertial", pos="0 0.112 0", mass="0.015", diaginertia="3e-6 3e-7 3e-6")
    ET.SubElement(pb, "joint", name=f"{prefix}probe_slide", type="slide", axis="0 -1 0", range=f([0, comp["travel"]]),
                  stiffness=f(k), springref=f(-comp["preload_n"] / k), damping="2.0", armature="0.002",
                  solreflimit="0.004 1")
    col = rgba_hex(tool["handle_color"])
    if stock:
        # plain multimeter probe pinched low on its handle: handle -> finger guard -> insulated shaft -> steel tip.
        # The slide joint + switch stand in for the give of the grip / arm and a servo-load contact detection.
        y0 = grip.get("handle_y0", 0.064)
        ET.SubElement(pb, "geom", name=f"{prefix}probe_handle", type="cylinder", size="0.0055",
                      fromto=f([0, y0, 0, 0, tip - 0.034, 0]), rgba=col, **ARM)
        ET.SubElement(pb, "geom", name=f"{prefix}probe_guard", type="cylinder", size="0.0085",
                      fromto=f([0, tip - 0.034, 0, 0, tip - 0.031, 0]), rgba=col, group="1", **NOCOL)
        ET.SubElement(pb, "geom", name=f"{prefix}probe_neck", type="cylinder", size="0.0032",
                      fromto=f([0, tip - 0.031, 0, 0, tip - 0.016, 0]), rgba=col, **ARM)
        ET.SubElement(pb, "geom", name=f"{prefix}probe_shaft", type="cylinder", size="0.001",
                      fromto=f([0, tip - 0.016, 0, 0, tip - 0.009, 0]), rgba="0.82 0.82 0.84 1", **ARM)
    else:
        y_nose = 0.111   # carrier nose ends here; handle -> finger guard -> steel shaft -> needle
        ET.SubElement(pb, "geom", name=f"{prefix}probe_handle", type="cylinder", size="0.0047",
                      fromto=f([0, y_nose - 0.004, 0, 0, tip - 0.018, 0]), rgba=col, **ARM)
        ET.SubElement(pb, "geom", name=f"{prefix}probe_guard", type="cylinder", size="0.0062",
                      fromto=f([0, tip - 0.024, 0, 0, tip - 0.021, 0]), rgba=col, group="1", **NOCOL)
        ET.SubElement(pb, "geom", name=f"{prefix}probe_shaft", type="cylinder", size="0.001",
                      fromto=f([0, tip - 0.018, 0, 0, tip - 0.009, 0]), rgba="0.82 0.82 0.84 1", **ARM)
    ET.SubElement(pb, "geom", name=f"{prefix}probe_tip", type="capsule", size="0.0006",
                  fromto=f([0, tip - 0.009, 0, 0, tip - 0.0006, 0]), rgba="0.82 0.82 0.84 1",
                  friction="1.0 0.005 0.0001", condim="4", **ARM)   # sharp point bites into solder
    ET.SubElement(pb, "site", name=f"{prefix}needle", pos=f([0, tip, 0]), size="0.0005", group="4")
    # TCP = unloaded needle tip, rigid on the gripper (planning never moves the spring)
    ET.SubElement(gb, "site", name=f"{prefix}tcp", pos=f([x, tip, 0]), quat="0.7071068 -0.7071068 0 0",
                  size="0.002", rgba="0 1 0 0.6", group="4")
    # lead leaves the carrier sideways (-z)
    ET.SubElement(gb, "site", name=f"{prefix}cable_anchor",
                  pos=f([x, grip.get("handle_y0", 0.064) - 0.004, -0.004] if stock else [x, 0.066, -0.0135]), size="0.002", group="4")


def _holder_frame(grip: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Holder STL (mm) -> gripper-base frame. Returns (R, t) of the mesh and (R, t) of the probe frame
    (origin = clip front face centre, +y = toward the needle, +z = clip opening)."""
    a = -np.array([-0.017144, -0.999812, 0.009029])        # motor-7 axis out of the horn (rev_motor_07, flipped)
    a /= np.linalg.norm(a)
    hy = np.array([0.0, 0.0, 1.0]) - a[2] * a               # STL +y -> gripper +z (needle tilts to -z)
    hy /= np.linalg.norm(hy)
    r = math.radians(grip.get("roll_deg", 0.0) + grip.get("mount_offset_deg", 0.0))
    hz = np.cross(a, hy)
    hy, hz = math.cos(r) * hy + math.sin(r) * hz, -math.sin(r) * hy + math.cos(r) * hz
    R = np.column_stack([a, hy, hz])
    t = -R @ np.array(grip["horn_center"]) / 1000.0         # horn centre on the joint axis = body origin
    d = R @ (np.array(grip["bore_dir"], float) / np.linalg.norm(grip["bore_dir"]))
    tz = hz - (hz @ d) * d
    tz /= np.linalg.norm(tz)
    Rt = np.column_stack([np.cross(d, tz), d, tz])
    tt = R @ np.array(grip["bore_front"]) / 1000.0 + t
    fit = grip.get("tool_fit")
    if fit:   # pin pipeline: the probe sits where the arm's calibration fitted the needle (tip + direction)
        d = np.asarray(fit["axis"], float)
        d /= np.linalg.norm(d)
        tz = tz - (tz @ d) * d
        tz /= np.linalg.norm(tz)
        Rt = np.column_stack([np.cross(d, tz), d, tz])
        tt = np.asarray(fit["offset"], float) - grip["tip_y"] * d
    return R, t, Rt, tt


def _add_holder(gb: ET.Element, prefix: str, tool: dict, grip: dict):
    """Printed multimeter-probe holder bolted on the motor-7 horn, probe snapped into its C-clip.
    Strips the stock gripper (base, motor 8, gear, jaws) from the gripper body; the body keeps its name so the
    kinematics still finds it."""
    for c in list(gb):
        if c.tag in ("geom", "frame", "body", "inertial"):
            gb.remove(c)
    ET.SubElement(gb, "inertial", pos="0.015 0.012 0", mass="0.03", diaginertia="1e-5 1e-5 1e-5")   # holder + probe
    R, t, Rt, tt = _holder_frame(grip)
    ET.SubElement(gb, "geom", name=f"{prefix}tool_holder", type="mesh", mesh=grip["mesh"], pos=f(t), quat=f(mat2quat(R)),
                  rgba=HOLDER_RGBA, **ARM)   # convex hull is fine for collisions (35 x 47 x 19 mm block)
    fr = ET.SubElement(gb, "frame", pos=f(tt), quat=f(mat2quat(Rt)))
    tip = grip["tip_y"]
    comp = grip["compliance"]
    k = comp["rate_n_per_mm"] * 1000.0
    pb = ET.SubElement(fr, "body", name=f"{prefix}probe", gravcomp="1")
    ET.SubElement(pb, "inertial", pos=f([0, tip - 0.08, 0]), mass="0.02", diaginertia="3e-5 3e-7 3e-5")
    ET.SubElement(pb, "joint", name=f"{prefix}probe_slide", type="slide", axis="0 -1 0", range=f([0, comp["travel"]]),
                  stiffness=f(k), springref=f(-comp["preload_n"] / k), damping="2.0", armature="0.002",
                  solreflimit="0.004 1")
    col = rgba_hex(tool["handle_color"])
    grey = "0.45 0.46 0.47 1"
    steel = "0.82 0.82 0.84 1"
    r = grip["carrier_d"] / 2
    # measured probe (mm from the needle tip): strain relief 142-123, grip Ø9.5 123-44, neck 44-37, guard Ø15 37-31,
    # red nose 31-13, steel needle 13-0
    for name, rad, y0, y1, rgba, c in [
        ("probe_relief", 0.0035, 0.142, 0.123, grey, ARM), ("probe_handle", r, 0.123, 0.0437, grey, ARM),
        ("probe_neck", 0.004, 0.0437, 0.0367, grey, ARM), ("probe_guard", 0.0075, 0.0367, 0.0311, grey, NOCOL),
        ("probe_nose", 0.0035, 0.0311, 0.0134, col, ARM), ("probe_shaft", 0.00075, 0.0134, 0.009, steel, ARM)]:
        ET.SubElement(pb, "geom", name=f"{prefix}{name}", type="cylinder", size=f(rad),
                      fromto=f([0, tip - y0, 0, 0, tip - y1, 0]), rgba=rgba, **c)
    ET.SubElement(pb, "geom", name=f"{prefix}probe_tip", type="capsule", size="0.0006",
                  fromto=f([0, tip - 0.009, 0, 0, tip - 0.0006, 0]), rgba=steel,
                  friction="1.0 0.005 0.0001", condim="4", **ARM)
    ET.SubElement(pb, "site", name=f"{prefix}needle", pos=f([0, tip, 0]), size="0.0005", group="4")
    ET.SubElement(fr, "site", name=f"{prefix}tcp", pos=f([0, tip, 0]), quat="0.7071068 -0.7071068 0 0",
                  size="0.002", rgba="0 1 0 0.6", group="4")
    ET.SubElement(fr, "site", name=f"{prefix}cable_anchor", pos=f([0, tip - 0.142, 0]), size="0.002", group="4")


# ----------------------------------------------------------------------------- environment

def _box(parent, name, center, half, rgba="0.8 0.8 0.8 1", col=ENV, quat=None, group="3"):
    a = dict(name=name, type="box", pos=f(center), size=f(half), rgba=rgba, group=group, **col)
    if quat is not None:
        a["quat"] = f(quat)
    return ET.SubElement(parent, "geom", **a)


def _tilted(d: float, tilt_deg: float, x: float, y: float, z: float) -> list[float]:
    """Instrument-local point on a box that is tilted back by its front feet (pivot = back-bottom edge)."""
    a = math.radians(tilt_deg)
    yr, zr = y - d / 2, z
    return [x, d / 2 + yr * math.cos(a) + zr * math.sin(a), -yr * math.sin(a) + zr * math.cos(a)]


def _environment(wb: ET.Element, cfg: dict, meta: dict):
    t = cfg["table"]
    W, D = t["size"]
    H, th = t["height"], t["thickness"]
    ET.SubElement(wb, "geom", name="floor", type="plane", pos=f([0, 0, -H]), size="4 4 0.1", rgba="0.6 0.5 0.4 1",
                  group="3", **ENV)
    _box(wb, "table_top", [0, 0, -th / 2], [W / 2, D / 2, th / 2])
    m = t.get("mat")
    if m:
        _box(wb, "esd_mat", [m["center"][0], m["center"][1], m["thickness"] / 2],
             [m["size"][0] / 2, m["size"][1] / 2, m["thickness"] / 2])
    for i, (sx, sy) in enumerate([(-1, -1), (1, -1), (-1, 1), (1, 1)]):
        _box(wb, f"table_leg{i}", [sx * (W / 2 - 0.06), sy * (D / 2 - 0.06), -(H + th) / 2],
             [0.04, 0.04, (H - th) / 2])

    s = cfg.get("superstructure")
    if s:
        for i, x in enumerate(s["posts_x"]):
            _box(wb, f"post{i}", [x, s["y"], s["height"] / 2], [0.025, 0.04, s["height"] / 2])
        pz0, pz1 = s["panel"]["z"]
        pd = s["panel"]["depth"]
        _box(wb, "power_panel", [0, s["y"] + 0.01, (pz0 + pz1) / 2],
             [abs(s["posts_x"][0]), pd / 2, (pz1 - pz0) / 2])
        _box(wb, "shelf", [0, s["y"] - 0.02, s["shelf"]["z"]], [abs(s["posts_x"][0]) + 0.02, s["shelf"]["depth"] / 2, 0.012])

    # fixture plate (+ markers are drawn by the frontend; positions in meta)
    fx = cfg["fixture"]
    fw, fd, fh = fx["size"]
    fb = ET.SubElement(wb, "body", name="fixture", pos=f([fx["pos"][0], fx["pos"][1], 0]),
                       quat=f(yaw_quat(fx["yaw_deg"])))
    _box(fb, "fixture_plate", [0, 0, fh / 2], [fw / 2, fd / 2, fh / 2], rgba="0.92 0.92 0.9 1")
    ms = fx["marker_size"]
    if fx.get("markers"):      # explicit layout (printed sheets taped to a base board): [{id, center: [x, y]}] in m
        markers = [{"id": mk["id"], "center": list(mk["center"]), "size": mk.get("size", ms), "rot_deg": mk.get("rot_deg", 0),
                    **({"inferred": True} if mk.get("inferred") else {})} for mk in fx["markers"]]
    else:                      # one marker in each corner of the plate
        ins = fx["marker_inset"]
        cx, cy = fw / 2 - ins - ms / 2, fd / 2 - ins - ms / 2
        markers = [{"id": mid, "center": [sx * cx, sy * cy], "size": ms}
                   for mid, (sx, sy) in zip(fx["marker_ids"], [(-1, -1), (1, -1), (1, 1), (-1, 1)])]
    meta["fixture"] = {**fx, "markers": markers, "marker_ids": [mk["id"] for mk in markers], "top_z": fh}

    # instruments
    meta["instruments"] = {}
    for name, ins_cfg in cfg["instruments"].items():
        w, d, h = ins_cfg["size"]
        z0 = ins_cfg["pos"][2] if len(ins_cfg["pos"]) > 2 else 0.0   # optional z: standing on the baseboard
        body = ET.SubElement(wb, "body", name=f"inst_{name}", pos=f([ins_cfg["pos"][0], ins_cfg["pos"][1], z0]),
                             quat=f(yaw_quat(ins_cfg["yaw_deg"])))
        tilt = math.radians(ins_cfg.get("tilt_deg", 0))
        if tilt > 0.3:   # leaning back on a kickstand: the tilted body itself (an enclosing AABB walls off the arms)
            _box(body, f"inst_{name}_box", _tilted(d, ins_cfg["tilt_deg"], 0, 0, h / 2), [w / 2, d / 2, h / 2],
                 quat=[math.cos(tilt / 2), -math.sin(tilt / 2), 0, 0])
        else:
            _box(body, f"inst_{name}_box", [0, 0, h / 2], [w / 2, d / 2, h / 2])
        jacks = {}
        for jn, (jx, jz) in ins_cfg["jacks"].items():
            lp = _tilted(d, ins_cfg.get("tilt_deg", 0), jx, -d / 2 - 0.004, jz)
            ET.SubElement(body, "site", name=f"inst_{name}_{jn}", pos=f(lp), size="0.003", group="4")
            wx, wy = rot2d(lp[0], lp[1], ins_cfg["yaw_deg"])
            jacks[jn] = {"local": lp, "world": [ins_cfg["pos"][0] + wx, ins_cfg["pos"][1] + wy, z0 + lp[2]]}
        sx, sz = ins_cfg["screen"]["center"]
        sl = _tilted(d, ins_cfg.get("tilt_deg", 0), sx, -d / 2, sz)
        swx, swy = rot2d(sl[0], sl[1], ins_cfg["yaw_deg"])
        meta["instruments"][name] = {**ins_cfg, "jacks_resolved": jacks,
                                     "screen_world": [ins_cfg["pos"][0] + swx, ins_cfg["pos"][1] + swy, z0 + sl[2]]}

    for ob in cfg.get("obstacles", []):
        w, d, h = ob["size"]
        z0 = ob["pos"][2] if len(ob["pos"]) > 2 else 0.0   # optional z: hanging things (camera boom)
        body = ET.SubElement(wb, "body", name=f"obst_{ob['name']}", pos=f([ob["pos"][0], ob["pos"][1], z0]),
                             quat=f(yaw_quat(ob.get("yaw_deg", 0))))
        _box(body, f"obst_{ob['name']}", [0, 0, h / 2], [w / 2, d / 2, h / 2])
    meta["obstacles"] = cfg.get("obstacles", [])
    meta["table"] = t
    meta["superstructure"] = s or None


def _board(wb: ET.Element, cfg: dict, board: dict, meta: dict):
    fx = cfg["fixture"]
    bc = cfg["board"]
    plate_top = fx["size"][2]
    t = board["thickness"] / 1000
    under = board.get("stack_below", 0.0) / 1000      # e.g. the Pi Zero + its printed holder under a HAT
    top_z = plate_top + fx["standoff"] + under + t
    ox, oy = rot2d(bc["offset"][0], bc["offset"][1], fx["yaw_deg"])
    pos = [fx["pos"][0] + ox, fx["pos"][1] + oy, top_z]
    yaw = fx["yaw_deg"] + bc.get("yaw_deg", 0)
    body = ET.SubElement(wb, "body", name="pcb", mocap="true", pos=f(pos), quat=f(yaw_quat(yaw)))
    W, Hh = board["size"][0] / 1000, board["size"][1] / 1000
    _box(body, "pcb_board", [0, 0, -t / 2], [W / 2, Hh / 2, t / 2], rgba="0.1 0.4 0.2 1")
    # 4 standoffs under the board
    for i, (sx, sy) in enumerate([(-1, -1), (1, -1), (-1, 1), (1, 1)]):
        ET.SubElement(body, "geom", name=f"pcb_standoff{i}", type="cylinder", size=f([0.0025, fx["standoff"] / 2]),
                      pos=f([sx * (W / 2 - 0.004), sy * (Hh / 2 - 0.004), -t - under - fx["standoff"] / 2]), group="3", **ENV)

    def bxy(p):  # board mm (origin bottom-left) -> body-local m (origin center)
        return [p[0] / 1000 - W / 2, p[1] / 1000 - Hh / 2]

    for c in board["components"]:
        if c["type"] in ("mounting_hole",):
            continue
        x, y = bxy(c["pos"])
        w, l, h = [v / 1000 for v in c["size"]]
        if h <= 0:
            continue
        name = f"pcbc_{c['ref']}"
        z0 = c.get("z0", 0.0) / 1000
        if z0 < 0:   # part of the stack under the board: real geometry for planning too (not hidden by the keep-out box)
            _box(body, f"pcbu_{c['ref']}", [x, y, z0 + h / 2], [w / 2, l / 2, h / 2], quat=yaw_quat(c.get("rot", 0)))
        elif c["type"] == "cap_elec":
            ET.SubElement(body, "geom", name=name, type="cylinder", size=f([w / 2, h / 2]), pos=f([x, y, h / 2]),
                          group="3", **ENV)
        elif c["type"] == "testpoint":
            if c["style"] == "loop":
                _box(body, name, [x, y, h / 2 - 0.0003], [w / 2, l / 2, h / 2 - 0.0003], quat=yaw_quat(c["rot"]))
        else:
            _box(body, name, [x, y, h / 2], [w / 2, l / 2, h / 2], quat=yaw_quat(c.get("rot", 0)))
    for p in board["pads"]:
        x, y = bxy(p["pos"])
        z = p["z"] / 1000
        r = p["r"] / 1000
        if p["kind"] == "header_male":
            # the whole pin is conductive
            ET.SubElement(body, "geom", name=f"pad:{p['id']}", type="box", size=f([0.00032, 0.00032, (z - 0.0025) / 2 + 0.0002]),
                          pos=f([x, y, 0.0025 + (z - 0.0025) / 2]), group="3", **ENV)
        else:
            ET.SubElement(body, "geom", name=f"pad:{p['id']}", type="cylinder", size=f([r, 0.00012]),
                          pos=f([x, y, z + 0.0001]), group="3", **ENV)
        ET.SubElement(body, "site", name=f"padsite:{p['id']}", pos=f([x, y, z]), size="0.0006", group="5")

    meta["board"] = {**board, "pose": {"pos": pos, "yaw_deg": yaw}, "top_z": top_z}


# ----------------------------------------------------------------------------- cables

def _bezier(p0, c, p1, n=200):
    s = np.linspace(0, 1, n)[:, None]
    return (1 - s) ** 2 * p0 + 2 * (1 - s) * s * c + s ** 2 * p1


def _cable_path(a: np.ndarray, out_dir: np.ndarray, b: np.ndarray, length: float, radius: float) -> np.ndarray:
    """Polyline from jack `a` (leaving along out_dir) to `b`, sagging onto the table, with arc length ~= length."""
    p1 = a + out_dir * 0.03
    mid = (p1 + b) / 2
    side = np.cross([0, 0, 1], b - p1)
    side = side / (np.linalg.norm(side) + 1e-9)

    def build(k):
        c = mid + np.array([0, 0, -k]) + side * k * 0.6
        pts = np.vstack([a[None], _bezier(p1, c, b)])
        pts[1:-1, 2] = np.maximum(pts[1:-1, 2], radius + 0.0005)
        return pts

    def plen(pts):
        return float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())

    lo, hi = 0.0, 3.0
    for _ in range(50):
        k = (lo + hi) / 2
        if plen(build(k)) < length:
            lo = k
        else:
            hi = k
    return build((lo + hi) / 2)


def _resample(pts: np.ndarray, n_seg: int) -> np.ndarray:
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    s = np.linspace(0, d[-1], n_seg + 1)
    return np.stack([np.interp(s, d, pts[:, i]) for i in range(3)], axis=1)


def _frame_x(v: np.ndarray, prev: np.ndarray | None) -> np.ndarray:
    x = v / np.linalg.norm(v)
    ref = prev[:, 2] if prev is not None else np.array([0, 0, 1.0])
    if abs(np.dot(ref, x)) > 0.95:
        ref = np.array([0, 1.0, 0]) if abs(x[1]) < 0.9 else np.array([1.0, 0, 0])
    y = np.cross(ref, x)
    y /= np.linalg.norm(y)
    z = np.cross(x, y)
    return np.stack([x, y, z], axis=1)


PLUG_LEN = 0.026      # rigid banana plug + strain relief: the lead leaves the jack along its axis for this long
ROUTE_SEG = 0.05      # capsule length on the routed (table) part of a full lead


def _lead_points(a, out_dir, route, b, slack, radius, n_slack):
    """Nodes of one continuous lead: jack -> plug end -> route waypoints -> sagging slack -> gripper anchor.
    Route waypoints are exact nodes (so clips can pin them); returns (points, node index of each waypoint)."""
    pts = [a, a + out_dir * PLUG_LEN]
    way_idx = []
    for w in (np.asarray(r, float) for r in route or []):
        p0 = pts[-1]
        n = max(1, int(math.ceil(np.linalg.norm(w - p0) / ROUTE_SEG)))
        pts += [p0 + (w - p0) * (k / n) for k in range(1, n + 1)]
        way_idx.append(len(pts) - 1)
    p0 = pts[-1]
    d = b - p0
    if route:
        d = d.copy()
        d[2] = 0
    sag = _resample(_cable_path(p0, d / (np.linalg.norm(d) + 1e-9), b, slack, radius), n_slack)
    pts += list(sag[1:])
    return np.array(pts), way_idx


def _add_cable(wb, eq, name, pts, radius, rgba, end_site_target, clips=()):
    """Capsule chain along pts. Body 0 (the plug) is welded to the world; the rest hang on ball joints.
    clips: node indices pinned to the table (adhesive cable clips) with a connect equality each."""
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    n_seg = len(seg)
    parent = wb
    prevR = None
    bodies = []
    for i in range(n_seg):
        v = pts[i + 1] - pts[i]
        R = _frame_x(v, prevR)
        if prevR is None:
            pos, quat = pts[0], mat2quat(R)
        else:
            pos = prevR.T @ (pts[i] - pts[i - 1])
            quat = mat2quat(prevR.T @ R)
        bname = f"{name}_{i}"
        body = ET.SubElement(parent, "body", name=bname, pos=f(pos), quat=f(quat))
        if i > 0:
            ET.SubElement(body, "joint", name=f"{bname}_j", type="ball", damping="0.0008", armature="2e-6",
                          stiffness="0.00002")
        if i in clips:
            ET.SubElement(body, "site", name=f"{bname}_clip", pos="0 0 0", size="0.001", group="5")
            ET.SubElement(wb, "site", name=f"{bname}_clip_w", pos=f(pts[i]), size="0.001", group="5")
            ET.SubElement(eq, "connect", name=f"{bname}_clip", site1=f"{bname}_clip", site2=f"{bname}_clip_w",
                          solref="0.01 1")
        L = float(seg[i])
        ET.SubElement(body, "geom", name=f"{bname}_g", type="capsule", size=f(radius), fromto=f([0, 0, 0, L * 0.98, 0, 0]),
                      rgba=rgba, density="1600", friction="0.8 0.01 0.0001", group="2",
                      solref="0.005 1", margin="0.001", **CABLE)   # stiff + early contact: a 1.8 mm lead vs a fast arm
        if i == n_seg - 1:
            ET.SubElement(body, "site", name=f"{name}_end", pos=f([L, 0, 0]), size="0.002", group="4")
        bodies.append(bname)
        parent = body
        prevR = R
    ET.SubElement(eq, "connect", name=f"{name}_attach", site1=f"{name}_end", site2=end_site_target,
                  solref="0.004 1", solimp="0.95 0.99 0.001")
    return bodies


def _adapter(cfg: dict, meta: dict) -> dict:
    """World positions of the red/black binding posts of the BNC-to-dual-banana adapter on the scope input."""
    w = cfg["wiring"]
    ad = w["adapter"]
    ins = meta["instruments"][ad["instrument"]]
    jack = np.array(ins["jacks_resolved"][ad["jack"]]["world"])
    yaw = ins["yaw_deg"]
    out = np.array([*rot2d(0, -1, yaw), 0.0])
    side = np.array([*rot2d(1, 0, yaw), 0.0])
    posts = {k: (jack + out * ad["out"] + side * dx).round(5).tolist() for k, dx in ad["posts"].items()}
    return {**w, "jack_world": jack.tolist(), "out": out.tolist(), "posts_world": posts}


def _cable_start(src: dict, meta: dict) -> tuple[np.ndarray, np.ndarray]:
    if "adapter" in src:
        w = meta["wiring"]
        return np.array(w["posts_world"][src["adapter"]]), np.array(w["out"])
    ins = meta["instruments"][src["instrument"]]
    return np.array(ins["jacks_resolved"][src["jack"]]["world"]), np.array([*rot2d(0, -1, ins["yaw_deg"]), 0.0])


# ----------------------------------------------------------------------------- main build

def build_scene(cfg: dict | None = None, board_id: str | None = None, _anchors: dict | None = None) -> SceneBuild:
    cfg = cfg or load_config()
    if board_id:
        cfg = {**cfg, "board": {**cfg["board"], "id": board_id}}
    board = load_board(cfg["board"]["id"])
    meta: dict = {"arms": [], "cables": []}

    mj = ET.Element("mujoco", model="pcb_test_bench")
    ET.SubElement(mj, "compiler", angle="radian", meshdir=str(MESH_DIR), boundmass="0.001", boundinertia="1e-7",
                  autolimits="true")
    # elliptic cones + impratio: a pressed needle sticks instead of creeping sideways (soft-contact artefact)
    ET.SubElement(mj, "option", timestep=f(cfg["sim"]["timestep"]), integrator="implicitfast",
                  noslip_iterations="0", cone="elliptic", impratio="10")
    ET.SubElement(mj, "size", memory="64M")
    vis = ET.SubElement(mj, "visual")
    ET.SubElement(vis, "global", offwidth="1280", offheight="960")
    asset = ET.SubElement(mj, "asset")
    wb = ET.SubElement(mj, "worldbody")
    eq = ET.SubElement(mj, "equality")
    contact = ET.SubElement(mj, "contact")
    act = ET.SubElement(mj, "actuator")

    _environment(wb, cfg, meta)
    _board(wb, cfg, board, meta)

    # planning-only keep-out box (mocap, collides with nothing in physics)
    ko = ET.SubElement(wb, "body", name="keepout", mocap="true", pos="0 0 -1")
    ET.SubElement(ko, "geom", name="keepout", type="box", size="0.01 0.01 0.01", rgba="1 0.5 0 0.15", group="5",
                  contype="8", conaffinity="0")

    meshes_added = False
    for arm in cfg["arms"]:
        p = f"{arm['name']}/"
        tool = cfg["tools"][arm["tool"]]
        grip = {**cfg["gripper"], **({"tool_fit": arm["tool_fit"]} if arm.get("tool_fit") else {})}
        children, meshes = _robot_tree(p, tool, grip, arm.get("color"))
        if not meshes_added:
            for m in meshes:
                asset.append(m)
            meshes_added = True
        base = ET.SubElement(wb, "body", name=f"{p}base", pos=f([arm["base"][0], arm["base"][1], arm["base"][2]]),
                             quat=f(mat2quat(np.array(arm["base_rot"])) if arm.get("base_rot") else yaw_quat(arm["yaw_deg"])))
        for c in children:
            base.append(c)
        # needle bite: a sharp needle pressed onto solder/plating doesn't skate. MuJoCo's soft contacts let a tilted
        # point creep ~0.3 mm/s, so while the contact switch is on the sim pins the point (sim.py toggles it)
        ET.SubElement(wb, "site", name=f"{p}bite_anchor", pos="0 0 -1", size="0.0005", group="5")
        ET.SubElement(eq, "connect", name=f"{p}bite", site1=f"{p}needle", site2=f"{p}bite_anchor", active="false",
                      solref="0.004 1")
        for j, jn in enumerate(ARM_JOINTS):
            ET.SubElement(act, "position", name=f"{p}act{j + 1}", joint=f"{p}{jn}", kp=f(cfg["motion"]["servo_kp"]), dampratio="1.0",
                          forcerange="-2.94 2.94", inheritrange="1")
        meta["arms"].append({"name": arm["name"], "prefix": p, "tool": arm["tool"], "tool_cfg": tool,
                             "joints": [f"{p}{jn}" for jn in ARM_JOINTS], "home": arm["home"], "base": arm["base"],
                             "yaw_deg": arm["yaw_deg"], "color": arm.get("color")})
        # joint armature/damping on the arm (servo gearbox)
    # cables (red/black probe leads from the BNC-to-banana adapter on the scope, patch leads to the DMM)
    wiring = cfg.get("wiring") or {}
    meta["wiring"] = _adapter(cfg, meta) if wiring.get("adapter") else None
    for cab in cfg.get("cables", []):
        a, out = _cable_start(cab["from"], meta)
        to = cab["to"]
        col = cab["color"].lstrip("#")
        rgba = " ".join(f"{int(col[i:i + 2], 16) / 255:.3f}" for i in (0, 2, 4)) + " 1"
        if cab.get("static"):
            if "adapter" in cab["from"]:
                a = a + out * 0.024   # stacked on the back of the probe lead's banana plug
            jack, jack_out = _cable_start(to, meta)
            route = cab.get("route")
            points = ([a.tolist(), (a + out * 0.024).tolist(), *route,
                       (jack + jack_out * 0.024).tolist(), jack.tolist()] if route else
                      _resample(_cable_path(a, out, jack, cab["length"], cab["radius"]), 40).round(5).tolist())
            meta["cables"].append({**cab, "static": True, "points": points,
                                   "anchor": a.tolist(), "bodies": [], "end_site": None})
            continue
        target_site = f"{to['arm']}/cable_anchor"
        if _anchors is None or target_site not in _anchors:
            continue  # first pass: anchors unknown yet
        b = np.array(_anchors[target_site])
        # One continuous simulated lead from the instrument jack to the gripper: the plug is rigid, the routed part
        # lies on the table (clipped at `clips`, default the last waypoint = strain-relief clip), the rest is slack.
        route = cab.get("route") or []
        pts, way_idx = _lead_points(a, out, route, b, cab["length"], cab["radius"], cab["segments"])
        ground = _anchors.get("__ground__")
        if ground:   # drape onto whatever is underneath (base boards, fixture plates) instead of starting inside it
            for i in range(2, len(pts) - 1):
                g = ground(pts[i]) + cab["radius"] + 0.0005
                pts[i, 2] = g if i in way_idx else max(pts[i, 2], g)   # waypoints (clips) sit on the surface
        clip_wp = cab.get("clips", [-1] if route else [])
        clip_nodes = sorted({way_idx[k] for k in clip_wp})
        bodies = _add_cable(wb, eq, cab["name"], pts, cab["radius"], rgba, target_site, clips=clip_nodes)
        # the lead's last segments hang off the probe's strain relief: don't let them fight their own anchor
        ap = f"{to['arm']}/"
        ET.SubElement(contact, "exclude", body1=bodies[0], body2=bodies[1])   # plug is static: no parent filter
        for bn in bodies[-3:]:
            for ab in ("probe", GRIPPER_BODY):
                ET.SubElement(contact, "exclude", body1=bn, body2=f"{ap}{ab}")
        meta["cables"].append({**cab, "bodies": bodies, "anchor": a.tolist(), "end_site": target_site,
                               "clip_points": [pts[i].round(5).tolist() for i in clip_nodes],
                               "clip_yaw": [round(math.atan2(*(pts[i + 1] - pts[i - 1])[1::-1]), 4) for i in clip_nodes],
                               "total_length": round(float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()), 3)})

    # self-collision excludes: neighbours two levels apart overlap at the elbow/wrist hulls
    for arm in cfg["arms"]:
        p = f"{arm['name']}/"
        chain = ["Joint_01_1", "Joint_02_1", "Joint_03_v1_1", "Joint_04_v1_1", "Joint_05_v1_1", "Joint_06_v1_1",
                 GRIPPER_BODY, "Gripper_Jaw_01_v1_1", "Gripper_Jaw_02_v1_1"]
        holder = cfg["gripper"].get("style") == "holder"
        if holder:
            chain = chain[:7]
        for i in range(len(chain) - 2):
            ET.SubElement(contact, "exclude", body1=f"{p}{chain[i]}", body2=f"{p}{chain[i + 2]}")
        for c in chain[:2]:   # the base (+ motor 1) collides now: not with its own first links
            ET.SubElement(contact, "exclude", body1=f"{p}base", body2=f"{p}{c}")
        ET.SubElement(contact, "exclude", body1=f"{p}{chain[6]}", body2=f"{p}{chain[4]}")
        if holder:
            ET.SubElement(contact, "exclude", body1=f"{p}probe", body2=f"{p}Joint_06_v1_1")
            continue
        ET.SubElement(contact, "exclude", body1=f"{p}Gripper_Jaw_01_v1_1", body2=f"{p}Gripper_Jaw_02_v1_1")
        ET.SubElement(contact, "exclude", body1=f"{p}Gripper_Jaw_01_v1_1", body2=f"{p}Joint_06_v1_1")
        ET.SubElement(contact, "exclude", body1=f"{p}Gripper_Jaw_02_v1_1", body2=f"{p}Joint_06_v1_1")
        for jb in ("Gripper_Jaw_01_v1_1", "Gripper_Jaw_02_v1_1", "Gripper_Gear_v1_1"):
            ET.SubElement(contact, "exclude", body1=f"{p}probe", body2=f"{p}{jb}")

    # keyframe: arms at home, cables at their generated (relaxed) shape
    ET.indent(mj)
    xml = ET.tostring(mj, encoding="unicode")
    meta["cameras"] = cfg["cameras"]
    meta["sim"] = cfg["sim"]
    meta["motion"] = cfg["motion"]
    meta["gripper"] = {"style": "printed", **cfg["gripper"]}
    meta["bench"] = {k: cfg["bench"].get(k, "") for k in ("id", "name", "description")}
    return SceneBuild(xml=xml, meta=meta, cfg=cfg, board=board, arm_names=[a["name"] for a in cfg["arms"]])


def set_home(model: mujoco.MjModel, data: mujoco.MjData, cfg: dict):
    for arm in cfg["arms"]:
        for jn, q in zip(ARM_JOINTS, arm["home"]):
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"{arm['name']}/{jn}")
            data.qpos[model.jnt_qposadr[jid]] = q
            aid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, f"{arm['name']}/act{ARM_JOINTS.index(jn) + 1}")
            data.ctrl[aid] = q


def compile_scene(cfg: dict | None = None, board_id: str | None = None) -> tuple[SceneBuild, mujoco.MjModel]:
    """Two-pass build: pass 1 finds cable attachment points at the home pose, pass 2 adds the cables."""
    cfg = cfg or load_config()
    sb1 = build_scene(cfg, board_id)
    m1 = mujoco.MjModel.from_xml_string(sb1.xml)
    d1 = mujoco.MjData(m1)
    set_home(m1, d1, sb1.cfg)
    mujoco.mj_kinematics(m1, d1)
    anchors = {}
    for i in range(m1.nsite):
        anchors[m1.site(i).name] = d1.site_xpos[i].copy()
    env = np.array([m1.geom_contype[g] == 1 for g in range(m1.ngeom)])

    def ground(p, _gid=np.zeros(1, np.int32)) -> float:
        """Height of the top ENV surface below p (rays skip arm/cable geoms)."""
        start = np.array([p[0], p[1], p[2] + 0.04])
        for _ in range(6):
            dist = mujoco.mj_ray(m1, d1, start, np.array([0, 0, -1.0]), None, 1, -1, _gid)
            if dist < 0:
                return 0.0
            hit = start[2] - dist
            if env[_gid[0]]:
                return hit
            start[2] = hit - 1e-4
        return 0.0

    anchors["__ground__"] = ground
    sb = build_scene(cfg, board_id, _anchors=anchors)
    model = mujoco.MjModel.from_xml_string(sb.xml)
    sb.meta.update(frontend_meta(model, sb))
    return sb, model


# ----------------------------------------------------------------------------- frontend metadata

def frontend_meta(model: mujoco.MjModel, sb: SceneBuild) -> dict:
    """Everything the three.js client needs to mirror the MuJoCo state (body poses are streamed)."""
    bodies = [{"id": i, "name": model.body(i).name, "parent": int(model.body_parentid[i])} for i in range(model.nbody)]
    geoms = []
    for g in range(model.ngeom):
        name = model.geom(g).name
        role = _geom_role(name)
        if role is None:
            continue
        gt = int(model.geom_type[g])
        entry = {
            "id": g, "name": name, "body": int(model.geom_bodyid[g]), "role": role,
            "type": {mujoco.mjtGeom.mjGEOM_BOX: "box", mujoco.mjtGeom.mjGEOM_CAPSULE: "capsule",
                     mujoco.mjtGeom.mjGEOM_CYLINDER: "cylinder", mujoco.mjtGeom.mjGEOM_SPHERE: "sphere",
                     mujoco.mjtGeom.mjGEOM_MESH: "mesh", mujoco.mjtGeom.mjGEOM_PLANE: "plane"}.get(gt, "other"),
            "size": model.geom_size[g].tolist(), "rgba": model.geom_rgba[g].tolist(),
        }
        pos, quat = model.geom_pos[g].copy(), model.geom_quat[g].copy()
        if gt == mujoco.mjtGeom.mjGEOM_MESH:
            mid = int(model.geom_dataid[g])
            mname = model.mesh(mid).name
            # MuJoCo re-centres mesh vertices: v_mj = R(mesh_quat)^T (v_raw*scale - mesh_pos)
            # -> raw STL in body frame: p_body = geom_pos + R(geom_quat) R(mesh_quat)^T (v_raw*scale - mesh_pos)
            Rg = np.zeros(9)
            mujoco.mju_quat2Mat(Rg, quat)
            Rm = np.zeros(9)
            mujoco.mju_quat2Mat(Rm, model.mesh_quat[mid])
            R = Rg.reshape(3, 3) @ Rm.reshape(3, 3).T
            p = pos - R @ model.mesh_pos[mid]
            pos, quat = p, mat2quat(R)
            entry["mesh"] = mname
            entry["mesh_url"] = f"/models/elrobot/{mname}.stl"
            entry["mesh_scale"] = model.mesh_scale[mid].tolist()
        entry["pos"] = pos.tolist()
        entry["quat"] = quat.tolist()
        geoms.append(entry)
    cable_ids = []
    for c in sb.meta["cables"]:
        if c.get("static"):
            cable_ids.append({**c, "body_ids": [], "end_site_id": -1})
            continue
        cable_ids.append({**c, "body_ids": [mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, b) for b in c["bodies"]],
                          "end_site_id": mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, c["end_site"])})
    return {
        "bodies": bodies, "geoms": geoms, "cables": cable_ids, "nbody": model.nbody,
        "pcb_body": mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "pcb"),
        "fixture_body": mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "fixture"),
        "collision_geoms": [
            {"id": g, "name": model.geom(g).name, "body": int(model.geom_bodyid[g]),
             "type": int(model.geom_type[g]), "size": model.geom_size[g].tolist(),
             "pos": model.geom_pos[g].tolist(), "quat": model.geom_quat[g].tolist()}
            for g in range(model.ngeom)
            if model.geom_group[g] == 3 and model.geom_type[g] in (mujoco.mjtGeom.mjGEOM_BOX, mujoco.mjtGeom.mjGEOM_CYLINDER)
        ],
    }


def _geom_role(name: str) -> str | None:
    if not name:
        return None
    if "/col_" in name:
        return None          # collision-only primitives
    if "/probe" in name or "/tool_" in name:
        return "tool"
    if "/" in name:
        return "robot"
    if name.endswith("_g") and "_" in name:
        return "cable"
    return None
