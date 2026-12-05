"""Record one short clip per atomic robot skill from the live twin (web :3000 + a sim server).

SKILL_SIM=http://localhost:8775 records against a private sim (`BENCH=lab uvicorn ... --port 8775`): the page's
REST + WebSocket traffic to :8765 is rerouted there, so a shared bench on :8765 is never moved.

Headless Chrome on the GPU, the R3F canvas captured with MediaRecorder (no UI in the frame).
Each clip: unrecorded setup -> camera shot -> record while the skill runs -> raw webm in out/raw/.
Then run cut.py to trim the idle planning time, fit to <= 5 s and add the caption.

  NVIDIA laptop: __NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia uvx --with playwright python tools/skill_videos/record.py [clip ...]
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

SIM = os.environ.get("SKILL_SIM", "http://localhost:8765")
WEB = "http://localhost:3000"
OUT = Path(__file__).parent / "out" / "raw"

# three.js coords = (x, z, -y) of the MuJoCo world. Board centre (0, -0.09), top z 0.024; T1 row at y = -0.066.
WIDE = {"pos": [0.0, 0.36, 0.48], "target": [0.0, 0.06, 0.06]}
BOARD = {"pos": [-0.02, 0.22, 0.36], "target": [-0.015, 0.035, 0.07]}
MACRO_T12 = {"pos": [-0.07, 0.07, 0.15], "target": [-0.025, 0.034, 0.068]}

HOME = {"leader": [0, -1.22, -0.37, 0.67, 0, 1.7, 0], "follower": [0, -1.22, -0.37, 0.67, 0, 1.7, 0]}

# name -> (setup calls, recorded calls, shot)
CLIPS: dict[str, tuple[list, list, dict]] = {
    "home": (
        [("move_to", {"arm": "leader", "xyz": [-20, 10, 45], "frame": "fixture"})],
        [("home", {"arm": "leader"})], WIDE),
    "move_joints": (
        [],
        [("move_joints", {"arm": "leader", "q": [0.55, -0.9, -0.37, 0.25, 0, 1.3, 0]})], WIDE),
    "move_to": (
        [],
        [("move_to", {"arm": "leader", "xyz": [-25.25, 24.2, 30], "frame": "fixture"})], BOARD),
    "move_relative": (
        [("move_to", {"arm": "leader", "xyz": [-40, 0, 45], "frame": "fixture"})],
        [("move_relative", {"arm": "leader", "dx": 0.035, "speed": 0.03})], BOARD),
    "probe": (
        [],
        [("probe_pad", {"arm": "leader", "pad_id": "T1.2"})], BOARD),
    "reseat": (
        [("probe_pad", {"arm": "leader", "pad_id": "T1.2"})],
        [("reseat", {"arm": "leader", "dx_mm": 0.8, "dy_mm": 0.0, "lift_mm": 2.0})], MACRO_T12),
    "retract": (
        [("probe_pad", {"arm": "leader", "pad_id": "T1.2"})],
        [("retract", {"arm": "leader"})], BOARD),
    "check_pair": (
        [],
        [("probe_pad", {"arm": "follower", "pad_id": "T1.11"}), ("probe_pad", {"arm": "leader", "pad_id": "T1.2"})], WIDE),
}


def post(path: str, body: dict) -> dict:
    req = urllib.request.Request(SIM + path, json.dumps(body).encode(), {"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read())


def skill(name: str, args: dict) -> dict:
    r = post(f"/api/skills/{name}", {"args": args})
    if not r.get("ok", True):
        print(f"  ! {name} {args}: {r.get('error')}")
    return r


def reset():
    """Both probes up and both arms home (unrecorded)."""
    for arm in ("leader", "follower"):
        skill("retract", {"arm": arm})
    for arm in ("leader", "follower"):
        skill("home", {"arm": arm})


START_REC = """() => {
  const c = [...document.querySelectorAll('canvas')].sort((a, b) => b.width * b.height - a.width * a.height)[0];
  const rec = new MediaRecorder(c.captureStream(30), { mimeType: 'video/webm;codecs=vp9', videoBitsPerSecond: 12e6 });
  window.__chunks = [];
  rec.ondataavailable = (e) => e.data.size && window.__chunks.push(e.data);
  rec.start(250);
  window.__rec = rec;
}"""
STOP_REC = """() => new Promise((res) => {
  window.__rec.onstop = async () => {
    const b = new Blob(window.__chunks, { type: 'video/webm' });
    const r = new FileReader();
    r.onload = () => res(r.result.split(',')[1]);
    r.readAsDataURL(b);
  };
  window.__rec.stop();
})"""
SHOT = """(s) => {
  const c = window.__controls;
  c.object.position.set(...s.pos); c.target.set(...s.target);
  if (s.fov) { c.object.fov = s.fov; c.object.updateProjectionMatrix(); }
  c.update();
}"""


async def open_twin(p):
    """Headless Chrome (GPU via ANGLE/GL) on the twin, talking to SIM."""
    b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True,
                                args=["--use-angle=gl", "--ignore-gpu-blocklist"])
    pg = await b.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
    if not SIM.endswith(":8765"):
        import websockets

        async def rest(route):
            u = route.request.url
            await route.continue_(url=SIM + u[u.index(":8765") + 5:])

        await pg.route("**:8765/**", rest)

        async def ws(route):
            up = await websockets.connect(SIM.replace("http", "ws") + "/ws", max_size=None)
            route.on_message(lambda m: asyncio.ensure_future(up.send(m)))

            async def pump():
                async for m in up:
                    route.send(m)
            asyncio.ensure_future(pump())

        await pg.route_web_socket("**:8765/ws", ws)
    await pg.goto(WEB, wait_until="load")
    await pg.wait_for_function("() => !!window.__controls", timeout=90000)
    await pg.wait_for_timeout(7000)  # HDRI, textures, models
    return b, pg


async def main(names: list[str]):
    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        b, pg = await open_twin(p)
        post("/api/override", {"value": 1.0})
        try:
            for name in names:
                setup, calls, shot = CLIPS[name]
                print(f"[{name}] setup")
                await asyncio.to_thread(reset)
                for c in setup:
                    await asyncio.to_thread(skill, *c)
                await pg.evaluate(SHOT, shot)
                await pg.wait_for_timeout(900)  # let the AO / camera settle
                print(f"[{name}] record")
                await pg.evaluate(START_REC)
                await pg.wait_for_timeout(300)
                t0 = time.time()
                for c in calls:
                    r = await asyncio.to_thread(skill, *c)
                    print(f"  {c[0]}: ok={r.get('ok')} touched={r.get('touched')} truth={(r.get('sim_truth') or {}).get('pad')}")
                print(f"  {time.time() - t0:.1f}s")
                await pg.wait_for_timeout(500)
                data = await pg.evaluate(STOP_REC)
                (OUT / f"{name}.webm").write_bytes(base64.b64decode(data))
            await asyncio.to_thread(reset)
        finally:
            post("/api/override", {"value": 0.6})
            await b.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or list(CLIPS)))
