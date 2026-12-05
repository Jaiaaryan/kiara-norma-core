"""One-off: convert the ElRobot URDF to a raw MJCF body tree (robots/elrobot/elrobot_raw.xml).

The scene builder (benchsim/scene.py) post-processes this file (prefixes, tool, actuators).
Run: uv run python tools/urdf_to_mjcf.py
"""
import re
from pathlib import Path

import mujoco

ROOT = Path(__file__).resolve().parents[1]
urdf = (ROOT / "robots/elrobot/elrobot_follower.urdf").read_text()
meshdir = (ROOT.parent / "public/models/elrobot").resolve()
# MuJoCo's URDF importer reads <mujoco><compiler/></mujoco> extensions inside <robot>.
urdf = urdf.replace(
    "<robot name=\"Elrobot\" >",
    f'<robot name="Elrobot"><mujoco><compiler meshdir="{meshdir}" balanceinertia="true" boundmass="0.001" boundinertia="1e-7" discardvisual="false" fusestatic="true" strippath="true"/></mujoco>',
)
urdf = re.sub(r'filename="assets/', 'filename="', urdf)
tmp = ROOT / "robots/elrobot/_tmp.urdf"
tmp.write_text(urdf)
m = mujoco.MjModel.from_xml_path(str(tmp))
out = ROOT / "robots/elrobot/elrobot_raw.xml"
mujoco.mj_saveLastXML(str(out), m)
tmp.unlink()
print("saved", out, "nbody", m.nbody, "njnt", m.njnt, "ngeom", m.ngeom, "nmesh", m.nmesh)
