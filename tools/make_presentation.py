"""Record the /present showcase offline: lab bench, each board at a random pose, black probe on GND, red on the test pin.

The pitch page plays these files back and never talks to the sim server (the live twin stays all AI + skills).
Output: public/presentation/<name>.json  {scene, state, nbody, frames: base64 float32 pose frames (sim.pose_frame)}

Run: cd sim && PYTHONPATH=. uv run python ../tools/make_presentation.py [--seed N] [board ...]
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import threading
import time
from pathlib import Path

import numpy as np

from benchsim import vision
from benchsim.server import _jsonable
from benchsim.sim import Simulator
from benchsim.skills import SkillError, Skills

OUT = Path(__file__).resolve().parents[1] / "public" / "presentation"
# board, red probe net (lib/presentation.ts SHOWCASE must name the same boards)
SHOWCASE = [("mcu_devboard", "D13"), ("pico_board", "GP15"), ("power_board", "5V0"), ("automation_hat", "RELAY1_COM")]
OFFSET_MM = (45, 25)   # random board offset on the fixture (+-x, +-y)
MAX_FRAMES = 150


def pack(frames: list[bytes]) -> str:
    if len(frames) > MAX_FRAMES:   # keep the clip small: even subsample, always keep the last frame
        idx = np.linspace(0, len(frames) - 1, MAX_FRAMES).round().astype(int)
        frames = [frames[i] for i in idx]
    return base64.b64encode(b"".join(frames)).decode()


def save(name: str, sim: Simulator, frames: list[bytes], extra: dict | None = None):
    with sim.lock:
        scene, state = _jsonable(sim.meta), _jsonable(sim.snapshot())
    state["events"] = []
    data = {"scene": scene, "state": state, "nbody": int(sim.model.nbody), "frames": pack(frames), **(extra or {})}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(data, separators=(",", ":")))
    print(f"  -> {name}.json  {len(frames)} frames, {(OUT / f'{name}.json').stat().st_size // 1024} kB")


async def showcase(sk: Skills, sim: Simulator, board: str, signal: str, rng, tries: int) -> tuple[list[bytes], dict]:
    last = ""
    for k in range(tries):
        sim.halt()
        off = [rng.uniform(-OFFSET_MM[0], OFFSET_MM[0]) / 1000, rng.uniform(-OFFSET_MM[1], OFFSET_MM[1]) / 1000]
        yaw = float(rng.uniform(-180, 180))
        await asyncio.to_thread(sim.load, board, off, yaw)
        await asyncio.sleep(0.3)   # let the probes settle at home
        pads = sim.board["pads"]

        def pt(p):
            x, y = pad_world(sim, p)
            return {"x": float(x), "y": float(y), "height_mm": p["z"], "id": p["id"]}

        sigs = [pt(p) for p in pads if p.get("net") == signal]
        refs = [pt(p) for p in pads if p.get("net") == "GND"]
        sig = sigs[0]
        refs.sort(key=lambda r: (r["x"] - sig["x"]) ** 2 + (r["y"] - sig["y"]) ** 2)
        chk = await sk.check_pair(sig, refs[:5], frame="world")
        if not chk["ok"]:
            last = str(chk["tried"][:1])[:140]
            continue
        ref = next(r for r in refs if r["id"] == chk["reference"])
        steps = [(sim.role_arm["reference"], ref, sig), (sim.role_arm["signal"], sig, ref)]
        if chk["order"] == "signal_first":
            steps.reverse()
        frames: list[bytes] = [sim.pose_frame()]
        stop = threading.Event()

        def rec():
            while not stop.is_set():
                frames.append(sim.pose_frame())
                time.sleep(1 / 30)

        th = threading.Thread(target=rec, daemon=True)
        th.start()
        try:
            for arm, p, other in steps:
                r = await sk.probe(arm, p["x"], p["y"], frame="world", label=p["id"], auto_yield=False,
                                   height_mm=p["height_mm"], away_from=[other["x"], other["y"]])
                if not r["ok"]:
                    raise SkillError(f"{arm} on {p['id']}: no contact")
            await asyncio.sleep(0.6)
        except SkillError as e:
            last = str(e)[:140]
            continue
        finally:
            stop.set()
            th.join()
        tips = sim.tip_contacts()
        if not all(t["touching"] for t in tips.values()):
            last = f"contact lost {tips}"
            continue
        print(f"{board}: try {k + 1}, offset {np.round(np.array(off) * 1000, 1).tolist()} mm, yaw {yaw:.0f}, "
              f"red {sig['id']} black {ref['id']}  dmm {sim.dmm_state().get('display')}")
        return frames, {"signal": sig["id"], "reference": ref["id"]}
    raise SystemExit(f"{board}: no pose after {tries} tries ({last})")


def pad_world(sim: Simulator, pad: dict):
    import math
    bm = sim.meta["board"]
    W, H = bm["size"]
    lx, ly = (pad["pos"][0] - W / 2) / 1000, (pad["pos"][1] - H / 2) / 1000
    a = math.radians(bm["pose"]["yaw_deg"])
    return (bm["pose"]["pos"][0] + lx * math.cos(a) - ly * math.sin(a),
            bm["pose"]["pos"][1] + lx * math.sin(a) + ly * math.cos(a))


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--tries", type=int, default=30)
    ap.add_argument("boards", nargs="*")
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    sim = Simulator(bench="lab")
    sk = Skills(sim)
    sim.start()
    sim.override = 1.0
    sim.presentation_viewers = 1   # sim runs at sim.presentation_speed x wall clock
    try:
        if not args.boards:   # the lab bench as it stands (default board, arms at home) for the other slides
            await asyncio.sleep(0.5)
            save("lab", sim, [sim.pose_frame()])
            (OUT / "aruco").mkdir(parents=True, exist_ok=True)   # fixture markers (the live twin gets them from the sim)
            for m in sim.meta["fixture"]["markers"]:
                (OUT / "aruco" / f"{m['id']}.png").write_bytes(vision.marker_png(m["id"]))
        for board, signal in SHOWCASE:
            if args.boards and board not in args.boards:
                continue
            frames, extra = await showcase(sk, sim, board, signal, rng, args.tries)
            save(board, sim, frames, extra)
    finally:
        sim.stop()


if __name__ == "__main__":
    asyncio.run(main())
