"""Raw skill recordings -> public/skills/<name>.webm: idle planning time cut, fit to <= 5 s, captioned.

  uvx --with opencv-python-headless --with pillow --with fonttools --with brotli python tools/skill_videos/cut.py [clip ...]
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import cv2
import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
RAW = Path(__file__).parent / "out" / "raw"
DST = ROOT / "public" / "skills"
FPS = 30
MAX_S = 4.9
W, H = 960, 540   # output size (raw is 1280x720)

# caption per clip: (skill call, one line)
CAPTIONS = {
    "home": ("home(arm)", "collision-free path back to the parking pose"),
    "move_joints": ("move_joints(arm, q)", "joint-space move, planned around obstacles"),
    "move_to": ("move_to(arm, xyz)", "tip to a point, probe axis pointing down"),
    "move_relative": ("move_relative(arm, dx, dy, dz)", "straight-line tip jog, tool angle kept"),
    "probe": ("probe(arm, x, y)", "approach, fast descent, slow guarded touch"),
    "reseat": ("reseat(arm, dx, dy)", "lift, shift a hair, touch down again"),
    "retract": ("retract(arm)", "back out along the probe axis"),
    "check_pair": ("check_pair(signal, refs)", "plan both probes: black on GND, red on signal"),
}

YELLOW = (255, 240, 102)


def font(size: int) -> ImageFont.FreeTypeFont:
    f = TTFont(str(ROOT / "app" / "fonts" / "DepartureMono-Regular.woff2"))
    f.flavor = None
    buf = io.BytesIO()
    f.save(buf)
    buf.seek(0)
    return ImageFont.truetype(buf, size)


F_BIG, F_SMALL = font(22), font(15)


def caption_layer(name: str) -> Image.Image:
    call, line = CAPTIONS[name]
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pad, x0 = 14, 18
    w = max(d.textlength(call, font=F_BIG), d.textlength(line, font=F_SMALL)) + 2 * pad
    h = 22 + 15 + 3 * pad - 4
    y0 = H - 18 - h
    s = 4  # pixel-stepped corners (.px-corners)
    d.polygon([(x0 + s, y0), (x0 + w - s, y0), (x0 + w, y0 + s), (x0 + w, y0 + h - s), (x0 + w - s, y0 + h),
               (x0 + s, y0 + h), (x0, y0 + h - s), (x0, y0 + s)], fill=(8, 8, 8, 205))
    d.text((x0 + pad, y0 + pad - 2), call, font=F_BIG, fill=YELLOW + (255,))
    d.text((x0 + pad, y0 + pad + 26), line, font=F_SMALL, fill=(235, 235, 235, 255))
    tag = "PCB BENCH TWIN · SKILL"
    tw = d.textlength(tag, font=F_SMALL)
    d.text((W - tw - 18, 14), tag, font=F_SMALL, fill=(255, 255, 255, 170))
    return im


def read(path: Path):
    cap = cv2.VideoCapture(str(path))
    frames, ts = [], []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(cv2.resize(f, (W, H), interpolation=cv2.INTER_AREA))
        ts.append(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000)
    ts = np.array(ts)
    if len(ts) > 1 and not np.all(np.diff(ts) > 0):   # no usable timestamps -> assume 30 fps
        ts = np.arange(len(frames)) / FPS
    return frames, ts - ts[0]


def keep_times(frames, ts) -> list[float]:
    """Source times to sample: motion only, static stretches (planning) squeezed, then fit to MAX_S."""
    g = [cv2.GaussianBlur(cv2.cvtColor(cv2.resize(f, (240, 135)), cv2.COLOR_BGR2GRAY), (3, 3), 0).astype(np.float32) for f in frames]
    diff = np.r_[0, [float(np.mean(np.abs(a - b))) for a, b in zip(g[1:], g[:-1])]]
    floor = float(np.percentile(diff[1:], 15)) if len(diff) > 2 else 0.05   # render noise (AO, encoder)
    moving = diff > max(0.12, 3 * floor)
    moving = np.convolve(moving, np.ones(7), "same") > 0   # bridge dropped/duplicate frames
    if not moving.any():
        return list(np.arange(0, min(ts[-1], MAX_S), 1 / FPS)), 1.0
    i0, i1 = np.argmax(moving), len(moving) - 1 - np.argmax(moving[::-1])
    t_start, t_end = max(0.0, ts[i0] - 0.3), min(ts[-1], ts[i1] + 0.6)
    # timeline segments: static runs longer than 0.35 s are shortened to 0.2 s
    segs, t = [], t_start
    still_from = None
    for i in range(i0, i1 + 1):
        if not moving[i]:
            still_from = ts[i] if still_from is None else still_from
        else:
            if still_from is not None and ts[i] - still_from > 0.35:
                segs.append((t, still_from + 0.1))
                t = ts[i] - 0.1
            still_from = None
    segs.append((t, t_end))
    total = sum(b - a for a, b in segs)
    speed = max(1.0, total / MAX_S)
    out, acc = [], 0.0
    for a, b in segs:
        n = int((b - a) / speed * FPS)
        out += [a + k * speed / FPS for k in range(n)]
    return out, speed


def cut(name: str):
    frames, ts = read(RAW / f"{name}.webm")
    times, speed = keep_times(frames, ts)
    cap = caption_layer(name)
    alpha = np.asarray(cap)[:, :, 3:4].astype(np.float32) / 255
    rgb = np.asarray(cap)[:, :, 2::-1].astype(np.float32)  # RGBA -> BGR
    DST.mkdir(parents=True, exist_ok=True)
    out = DST / f"{name}.webm"
    vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"vp09"), FPS, (W, H))
    n = len(times)
    for k, t in enumerate(times):
        i = int(np.clip(np.searchsorted(ts, t), 0, len(frames) - 1))
        f = frames[i].astype(np.float32)
        f = f * (1 - alpha) + rgb * alpha
        # 0.2 s fade in / out
        fade = min(1.0, (k + 1) / 6, (n - k) / 6)
        vw.write(np.clip(f * fade, 0, 255).astype(np.uint8))
    vw.release()
    # poster frame (middle of the clip) for the page
    i = int(np.clip(np.searchsorted(ts, times[len(times) // 2]), 0, len(frames) - 1))
    cv2.imwrite(str(DST / f"{name}.jpg"), frames[i], [cv2.IMWRITE_JPEG_QUALITY, 82])
    print(f"{name}: {len(times) / FPS:.2f}s (x{speed:.2f}) -> {out.relative_to(ROOT)} {out.stat().st_size // 1024} kB")


if __name__ == "__main__":
    for n in sys.argv[1:] or [p.stem for p in sorted(RAW.glob("*.webm"))]:
        cut(n)
