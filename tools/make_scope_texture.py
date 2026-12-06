"""Scope front texture (GW Instek GDS-1104B) from the bench photo in assets/scope_front_photo.jpg.

The photo (1536 x 832 = 384 x 208 mm) was shot from above, so the bottom of the panel is ~12% narrower than the top
(keystone). This undoes it with a homography, paints the photo's background corners/edges with the frame colour,
sharpens and writes public/textures/scope_front.jpg at 2048 px wide.
Control positions in components/scene/Instruments.tsx and the jacks/screen in bench.yaml are in the rectified
1536 x 832 panel-pixel space (0.25 mm/px); `--map u v` prints where an old photo pixel lands.

  cd sim && uv run python ../tools/make_scope_texture.py [--map u v ...]
"""
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
W, H = 1536, 832
OUT_W = 2048
# outline of the panel in the photo (left = dark bezel edge, right = cream frame edge; both lean in by 0.108 px/px)
SRC = np.float32([[2, 0], [1532, 0], [1442, H], [92, H]])
DST = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
Hm = cv2.getPerspectiveTransform(SRC, DST)
CREAM = (214, 222, 226)  # BGR of the light frame


def map_px(u: float, v: float) -> tuple[float, float]:
    p = Hm @ np.array([u, v, 1.0])
    return p[0] / p[2], p[1] / p[2]


def main():
    if "--map" in sys.argv:
        a = [float(x) for x in sys.argv[sys.argv.index("--map") + 1:]]
        for u, v in zip(a[::2], a[1::2]):
            print(u, v, "->", *(round(x, 1) for x in map_px(u, v)))
        return
    img = cv2.imread(str(ROOT / "assets/scope_front_photo.jpg"))
    s = OUT_W / W
    S = np.diag([s, s, 1.0])
    out = cv2.warpPerspective(img, S @ Hm, (OUT_W, round(H * s)), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    h, w = out.shape[:2]
    # light frame on the left (cropped off in the photo) + rounded outer corners
    band = int(14 * s)
    out[:, :band] = CREAM
    out[:, w - int(5 * s):] = CREAM
    mask = np.zeros((h, w), np.uint8)
    r = int(22 * s)
    cv2.rectangle(mask, (r, 0), (w - r, h), 255, -1)
    cv2.rectangle(mask, (0, r), (w, h - r), 255, -1)
    for cx, cy in [(r, r), (w - r, r), (r, h - r), (w - r, h - r)]:
        cv2.circle(mask, (cx, cy), r, 255, -1, cv2.LINE_AA)
    out[mask == 0] = CREAM
    # soft edge shading so the frame reads as a rounded rim
    edge = cv2.GaussianBlur(cv2.erode(mask, np.ones((int(8 * s),) * 2, np.uint8)), (0, 0), 6 * s).astype(np.float32) / 255
    out = (out.astype(np.float32) * (0.82 + 0.18 * edge[..., None])).clip(0, 255)
    # unsharp mask: the photo is soft, the panel print should read crisp in the twin
    blur = cv2.GaussianBlur(out, (0, 0), 1.6 * s)
    out = cv2.addWeighted(out, 1.55, blur, -0.55, 0).clip(0, 255).astype(np.uint8)
    cv2.imwrite(str(ROOT / "public/textures/scope_front.jpg"), out, [cv2.IMWRITE_JPEG_QUALITY, 92])
    print("wrote", w, "x", h)


if __name__ == "__main__":
    main()
