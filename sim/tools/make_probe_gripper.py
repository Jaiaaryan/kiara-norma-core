"""Generate the printable probe gripper for the ElRobot (STL, mm) - also used by the digital twin.

    cd sim && PYTHONPATH=. uv run --with manifold3d python tools/make_probe_gripper.py

Design (gripper-base frame "GB": +y = along the jaws / probe axis, jaws close along x, z = across):
- Probe_Jaw_01/02: the stock ElRobot jaw carriage (rack + slide, unchanged = drop-in) with a new stiff
  finger: 90 deg V-groove along the probe axis. Two V-grooves centre a Ø16 cylinder on 4 lines -> the
  probe axis is defined by the jaws, not by how hard the servo squeezes.
- Probe_Carrier: Ø16 sleeve that the jaws clamp. Its front collar sits against the finger tips, so the
  probing force goes straight into the jaws (form fit, not friction). A key rib between the jaw faces
  stops it from rotating. Inside: the probe in a sliding collet on a spring (4 mm compliance, ~0.6 N
  preload, ~0.25 N/mm) with a magnet + hall sensor = contact switch. Cable leaves sideways (-z).
- Probe_Carrier_Cam: same carrier + bracket for the follower's wrist camera (above the probe, +z).
- Probe_Slider: split collet that clamps the needle test probe and slides in the carrier bore.
Jaws are exported in the original ElRobot CAD frame (same frame as Gripper_Jaw_0x_v1_1.stl).
"""
from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import manifold3d as m3
import mujoco
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
MESH_DIR = ROOT / "public/models/elrobot"
RAW = ROOT / "sim/robots/elrobot/elrobot_raw.xml"

# ---- design parameters (mm, GB frame) - keep in sync with sim/config/bench.yaml -> gripper
AXIS_X = 1.5          # probe axis between the jaw faces (stock jaws are symmetric about x = 1.5)
D_CARRIER = 16.0      # carrier sleeve diameter
FACE = 4.0            # jaw face distance from the axis when clamped (V contact lines at 5.66 mm)
STROKE = 7.0          # jaw travel open -> clamped (each side); stock jaw allows 25.5
FINGER_T = 12.0       # finger thickness (x)
FINGER_H = 24.0       # finger height (z)
Y_ROOT, Y_TIP = 58.0, 101.0   # finger extent along the probe axis (stock finger starts at y = 58)
COLLAR_D, COLLAR_L = 26.0, 4.0
BORE = 13.0           # carrier bore for the sliding collet
PROBE_D = 10.2        # needle test probe handle (Hirschmann PRÜF 2 style) - adjust to your probe
SEG = 96


# ------------------------------------------------------------------------------ mesh io
def read_stl(p: Path) -> m3.Manifold:
    b = p.read_bytes()
    n = struct.unpack("<I", b[80:84])[0]
    a = np.frombuffer(b[84:], dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]), count=n)
    v = a["v"].reshape(-1, 3).astype(np.float64)
    u, inv = np.unique(np.round(v, 4), axis=0, return_inverse=True)
    return m3.Manifold(m3.Mesh(vert_properties=u.astype(np.float32), tri_verts=inv.reshape(-1, 3).astype(np.uint32)))


def write_stl(man: m3.Manifold, p: Path):
    mesh = man.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3].astype(np.float32)
    t = np.asarray(mesh.tri_verts)
    tri = v[t]
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
    rec = np.zeros(len(t), dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]))
    rec["n"] = nrm
    rec["v"] = tri.reshape(-1, 9)
    p.write_bytes(b"probe gripper - pcb bench twin".ljust(80, b" ") + struct.pack("<I", len(t)) + rec.tobytes())
    print(f"  {p.relative_to(ROOT)}  {len(t)} tris  {man.volume() / 1000:.1f} cm3")


def affine(man: m3.Manifold, A: np.ndarray, c: np.ndarray) -> m3.Manifold:
    return man.transform(np.hstack([A, c[:, None]]).tolist())


# ------------------------------------------------------------------------------ primitives (GB frame)
def box(x0, x1, y0, y1, z0, z1):
    return m3.Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])


def cyl_y(r, y0, y1, x=AXIS_X, z=0.0, r1=None):
    c = m3.Manifold.cylinder(y1 - y0, r, r if r1 is None else r1, SEG)
    return c.rotate([-90, 0, 0]).translate([x, y0, z])


def prism_y(pts_xz, y0, y1):
    """Polygon in the (x, z) plane extruded along +y."""
    pts = [(x, -z) for x, z in pts_xz]
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
    cs = m3.CrossSection([pts if area > 0 else pts[::-1]])  # manifold wants counter-clockwise outlines
    return m3.Manifold.extrude(cs, y1 - y0).rotate([-90, 0, 0]).translate([0, y0, 0])


# ------------------------------------------------------------------------------ raw CAD frame -> GB
def raw_to_gb() -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Affine map (mm) from each stock gripper STL to the gripper-base frame, jaws at q = 0 (open)."""
    root = ET.parse(RAW).getroot()
    root.find("compiler").set("meshdir", str(MESH_DIR))
    m = mujoco.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)
    gb = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "Gripper_Base_v1_1")
    Rgb, pgb = d.xmat[gb].reshape(3, 3), d.xpos[gb]
    out = {}
    for g in range(m.ngeom):
        if m.geom_type[g] != mujoco.mjtGeom.mjGEOM_MESH or m.geom_group[g] == 1:
            continue
        mid = m.geom_dataid[g]
        name = m.mesh(mid).name
        if not name.startswith("Gripper_"):
            continue
        Rg = np.zeros(9)
        mujoco.mju_quat2Mat(Rg, m.geom_quat[g])
        Rm = np.zeros(9)
        mujoco.mju_quat2Mat(Rm, m.mesh_quat[mid])
        R_local = Rg.reshape(3, 3) @ Rm.reshape(3, 3).T             # body frame <- raw (scaled) frame
        p_local = m.geom_pos[g] - R_local @ m.mesh_pos[mid]
        b = m.geom_bodyid[g]
        Rb, pb = d.xmat[b].reshape(3, 3), d.xpos[b]
        A = Rgb.T @ Rb @ R_local                                     # rotation raw -> GB
        c = Rgb.T @ (Rb @ p_local + pb - pgb)                        # metres
        out[name] = (A, c * 1000.0)                                  # v_gb_mm = A v_raw_mm + c_mm
    return out


# ------------------------------------------------------------------------------ parts
def jaw(stock: m3.Manifold, side: int) -> m3.Manifold:
    """side +1 = Jaw_01 (x > axis), -1 = Jaw_02. Built at q = 0 (open): face at AXIS_X + side*(FACE+STROKE)."""
    keep = stock ^ box(-60, 60, -10, Y_ROOT + 2.0, -50, 50)          # carriage + finger root stub
    face = AXIS_X + side * (FACE + STROKE)
    back = face + side * FINGER_T
    xa, xb = sorted([face, back])
    finger = box(xa, xb, Y_ROOT, Y_TIP, -FINGER_H / 2, FINGER_H / 2)
    # root web: ties the finger into the stock carriage (which sits at |x| up to ~40)
    root_far = 40.0 if side > 0 else -38.0
    ra, rb = sorted([face, root_far])
    web = box(ra, rb, Y_ROOT, Y_ROOT + 10.0, -FINGER_H / 2 - 2, FINGER_H / 2 + 2)
    # gusset from the web to the finger back (stiffness against the probing moment)
    g0, g1 = sorted([back, back + side * 9.0])
    gusset = box(g0, g1, Y_ROOT, Y_ROOT + 22, -3, 3)
    body = finger + web + gusset
    # 90 deg V-groove along y (apex at a = R*sqrt2 from the axis, opening = face plane)
    a = D_CARRIER / 2 * np.sqrt(2)
    depth = a - FACE
    apex = AXIS_X + side * (a + STROKE)
    over = face - side * 1.0
    half = depth + 1.0
    groove = prism_y([(over, -half), (apex, 0.0), (over, half)], Y_ROOT - 1, Y_TIP + 1)
    body = body - groove
    return keep + body


def carrier(camera: bool) -> m3.Manifold:
    R = D_CARRIER / 2
    y_sleeve0 = Y_ROOT + 2.0
    sleeve = cyl_y(R, y_sleeve0, Y_TIP)
    collar = cyl_y(COLLAR_D / 2, Y_TIP, Y_TIP + COLLAR_L)
    nose = cyl_y(R, Y_TIP + COLLAR_L, Y_TIP + COLLAR_L + 6.0, r1=6.2)
    # anti-rotation key: rib on +z that runs between the two jaw faces (gap 2*FACE = 8 mm)
    key = box(AXIS_X - 1.6, AXIS_X + 1.6, y_sleeve0, Y_TIP, R - 1.0, R + 3.0)
    part = sleeve + collar + nose + key
    # rear cable exit boss on -z (the lead leaves sideways, away from the camera)
    boss = box(AXIS_X - 5, AXIS_X + 5, y_sleeve0, y_sleeve0 + 12, -R - 5, 0)
    part = part + boss
    if camera:
        # wrist-camera bracket: post on the collar + plate at z = 40 (camera sits on top)
        post = box(AXIS_X - 3.5, AXIS_X + 3.5, Y_TIP - 6, Y_TIP + COLLAR_L, R, 40.0)
        plate = box(AXIS_X - 14, AXIS_X + 14, Y_TIP - 14, Y_TIP + 10, 38.0, 41.5)
        rib = prism_y([(AXIS_X - 1.5, R), (AXIS_X + 1.5, R), (AXIS_X + 1.5, 38), (AXIS_X - 1.5, 38)], Y_TIP - 14, Y_TIP - 6)
        part = part + post + plate + rib
        # 1/4"-20 camera screw hole
        part = part - m3.Manifold.cylinder(10, 3.3, 3.3, 32).translate([AXIS_X, Y_TIP - 2, 34])
    # bore for the sliding collet (through), spring seat at the rear, cable slot (-z) long enough for 4 mm travel
    part = part - cyl_y(BORE / 2, y_sleeve0 + 4.0, Y_TIP + COLLAR_L + 7)
    part = part - cyl_y(4.5, y_sleeve0 - 1, y_sleeve0 + 4.5)              # spring centring pocket
    part = part - box(AXIS_X - 2.5, AXIS_X + 2.5, y_sleeve0 + 5, y_sleeve0 + 16, -R - 6, -2)
    # hall sensor pocket (A3144 / SS49E, TO-92) in the key rib
    part = part - box(AXIS_X - 2.2, AXIS_X + 2.2, Y_TIP - 22, Y_TIP - 17, R - 3.0, R + 4)
    return part


def slider() -> m3.Manifold:
    """Split collet: clamps the probe handle (PROBE_D), slides in the carrier bore, magnet pocket on top."""
    od, L = BORE - 0.4, 30.0
    tube = cyl_y(od / 2, 0, L, x=0) - cyl_y(PROBE_D / 2, -1, L + 1, x=0)
    clamp = box(-4.5, 4.5, L - 10, L, -od / 2 - 4.5, -od / 2 + 2)
    part = tube + clamp
    part = part - box(-0.6, 0.6, L - 14, L + 1, -od / 2 - 5, 0)            # slit
    part = part - m3.Manifold.cylinder(12, 1.6, 1.6, 24).rotate([0, 90, 0]).translate([-6, L - 5, -od / 2 - 1.8])  # M3
    part = part - box(-3.1, 3.1, 4, 6.2, od / 2 - 1.6, od / 2 + 1)        # 6x2 magnet
    return part


def main():
    tf = raw_to_gb()
    out = MESH_DIR
    print("writing")
    for name, side, new in [("Gripper_Jaw_01_v1_1", 1, "Probe_Jaw_01"), ("Gripper_Jaw_02_v1_1", -1, "Probe_Jaw_02")]:
        A, c = tf[name]
        stock_gb = affine(read_stl(MESH_DIR / f"{name}.stl"), A, c)
        part_gb = jaw(stock_gb, side)
        # back to the stock CAD frame -> drop-in replacement for the jaw STL
        write_stl(affine(part_gb, A.T, -A.T @ c), out / f"{new}.stl")
    write_stl(carrier(camera=False), out / "Probe_Carrier.stl")
    write_stl(carrier(camera=True), out / "Probe_Carrier_Cam.stl")
    write_stl(slider(), out / "Probe_Slider.stl")


if __name__ == "__main__":
    main()
