"""PCB definitions (sim/boards/*.json) -> expanded geometry + nets.

Board frame: mm, origin = bottom-left corner of the board, x right, y up, z = up from the board top.
The expanded board is used for: MuJoCo collision geoms, the three.js visual, and the electrical sim.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

BOARDS_DIR = Path(__file__).resolve().parents[1] / "boards"

FEMALE_HEADER_H = 8.5
MALE_HEADER_BASE_H = 2.5
MALE_PIN_H = 8.5
LOOP_TP_H = 5.0
SCREW_Z = 7.0            # screw head of a 3.5 mm terminal block above the board top (probe target)
SCREW_R = 1.2            # slotted screw head, radius
TERMINAL_DEPTH = 7.0


def list_boards() -> list[dict]:
    out = []
    for p in sorted(BOARDS_DIR.glob("*.json")):
        d = json.loads(p.read_text())
        out.append({"id": d["id"], "name": d["name"], "size": d["size"]})
    return out


def load_board(board_id: str) -> dict:
    p = BOARDS_DIR / f"{board_id}.json"
    if not p.exists():
        raise FileNotFoundError(f"unknown board {board_id}")
    return expand_board(json.loads(p.read_text()))


def _rot(x: float, y: float, deg: float) -> tuple[float, float]:
    a = math.radians(deg)
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def expand_board(d: dict) -> dict:
    comps: list[dict] = []
    pads: list[dict] = []
    silk: list[dict] = [dict(s, rot=s.get("rot", 0)) for s in d.get("silkscreen", [])]

    for c in d["components"]:
        t = c["type"]
        rot = c.get("rot", 0)
        cx, cy = c["pos"]
        if t == "header":
            n = c["pins"]
            rows = c.get("rows", 1)
            pitch = c.get("pitch", 2.54)
            cols = n // rows
            female = c.get("gender", "female") == "female"
            h = FEMALE_HEADER_H if female else MALE_HEADER_BASE_H
            comps.append({
                "ref": c["ref"], "type": "header", "gender": c.get("gender", "female"),
                "pos": [cx, cy], "rot": rot, "size": [cols * pitch, rows * pitch, h],
                "pins": n, "rows": rows, "pitch": pitch,
            })
            labels = c.get("labels", [""] * n)
            nets = c.get("nets", [None] * n)
            for i in range(n):
                col, row = (i % cols, i // cols) if rows == 1 else (i // rows, i % rows)
                lx = (col - (cols - 1) / 2) * pitch
                ly = (row - (rows - 1) / 2) * pitch
                ox, oy = _rot(lx, ly, rot)
                px, py = cx + ox, cy + oy
                pads.append({
                    "id": f"{c['ref']}.{i + 1}", "ref": c["ref"], "label": labels[i] if i < len(labels) else "",
                    "net": nets[i] if i < len(nets) else None, "pos": [round(px, 3), round(py, 3)],
                    "z": FEMALE_HEADER_H if female else MALE_PIN_H, "r": 0.75,
                    "kind": "header_female" if female else "header_male",
                })
                side = c.get("label_side", "below")
                lab = labels[i] if i < len(labels) else ""
                if lab and side != "none":
                    off = -(rows * pitch / 2 + 0.9) if side == "below" else (rows * pitch / 2 + 0.9)
                    sx, sy = _rot(lx, off, rot)
                    silk.append({"text": lab, "pos": [cx + sx, cy + sy], "size": 1.25, "rot": rot + 90,
                                 "anchor": "end" if side == "below" else "start"})
        elif t == "testpoint":
            loop = c.get("style", "pad") == "loop"
            pads.append({
                "id": c["ref"], "ref": c["ref"], "label": c.get("label", c["ref"]), "net": c.get("net"),
                "pos": [cx, cy], "z": LOOP_TP_H if loop else 0.05, "r": 1.0 if loop else 0.9,
                "kind": "tp_loop" if loop else "tp_pad",
            })
            comps.append({
                "ref": c["ref"], "type": "testpoint", "style": c.get("style", "pad"), "pos": [cx, cy], "rot": rot,
                "size": [3.2, 1.6, LOOP_TP_H] if loop else [1.8, 1.8, 0.05], "color": c.get("color", "#c9c9c9"),
            })
            silk.append({"text": c.get("label", c["ref"]), "pos": [cx, cy + (3.0 if loop else 2.3)], "size": 1.4, "rot": 0})
            silk.append({"text": c["ref"], "pos": [cx, cy - (3.0 if loop else 2.3)], "size": 1.0, "rot": 0})
        elif t == "terminal_block" and c.get("nets"):
            # screw terminal strip: one probe point per screw head (pads kind screw_terminal), local +x along the strip
            n = c["pins"]
            pitch = c.get("pitch", 3.5)
            size = c.get("size") or [n * pitch, TERMINAL_DEPTH, SCREW_Z - 0.1]
            comps.append({**c, "rot": rot, "size": size, "pitch": pitch})
            labels = c.get("labels", [""] * n)
            names = c.get("names", labels)
            for i in range(n):
                lx = (i - (n - 1) / 2) * pitch
                ox, oy = _rot(lx, 0.0, rot)
                pads.append({
                    "id": f"{c['ref']}.{i + 1}", "ref": c["ref"], "label": names[i] if i < len(names) else "",
                    "net": c["nets"][i] if i < len(c["nets"]) else None, "pos": [round(cx + ox, 3), round(cy + oy, 3)],
                    "z": SCREW_Z, "r": SCREW_R, "kind": "screw_terminal",
                })
                side = c.get("label_side", "below")
                lab = labels[i] if i < len(labels) else ""
                if lab and side != "none":
                    off = -(size[1] / 2 + 1.5) if side == "below" else (size[1] / 2 + 1.5)
                    sx, sy = _rot(lx, off, rot)
                    silk.append({"text": lab, "pos": [cx + sx, cy + sy], "size": 1.05, "rot": rot})
        elif t == "cap_elec":
            r, h = c["radius"], c["height"]
            comps.append({**c, "rot": rot, "size": [2 * r, 2 * r, h]})
        elif t == "mounting_hole":
            r = c.get("radius", 1.6)
            comps.append({**c, "rot": 0, "size": [2 * r, 2 * r, 0.0]})
        else:
            comps.append({**c, "rot": rot})

    pad_by_id = {p["id"]: p for p in pads}
    gclip = d.get("ground_clip")
    ground = pad_by_id.get(gclip) if gclip else next((p for p in pads if p["net"] == "GND"), None)
    return {
        "id": d["id"], "name": d["name"], "size": d["size"], "thickness": d.get("thickness", 1.6),
        "soldermask": d.get("soldermask", "#1d6a3b"), "silk": d.get("silk", "#f4f4f0"),
        "finish": d.get("finish", "hasl"), "components": comps, "pads": pads, "silkscreen": silk,
        "nets": d.get("nets", {}), "ground_pad": ground["id"] if ground else None,
        # stack underneath the board (HAT on a Pi): distance from the board bottom to the lowest face, mm
        "stack_below": d.get("stack_below", 0.0), "jumpers": d.get("jumpers", []), "dut": d.get("dut"),
    }
