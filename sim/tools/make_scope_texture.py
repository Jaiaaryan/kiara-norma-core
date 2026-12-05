"""Rectify the user's GDS-1104B front-panel photo into a texture (384 x 208 mm @ 4 px/mm)."""
import sys
import cv2
import numpy as np

src = sys.argv[1]
out = sys.argv[2]
img = cv2.imread(src)
# outer housing corners in the photo (TL, TR, BR, BL), picked by hand
pts = np.float32([[33, 292], [1931, 306], [1927, 1162], [37, 1156]])
W, H = 1536, 832
dst = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
M = cv2.getPerspectiveTransform(pts, dst)
tex = cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_CUBIC)
cv2.imwrite(out, tex, [cv2.IMWRITE_JPEG_QUALITY, 92])
def tf(x, y):
    p = M @ np.array([x, y, 1.0]); return p[:2] / p[2]
# active display area + BNC centres in the photo -> panel mm (x from centre, z from bottom)
for name, (x, y) in {"screen_tl": (192, 448), "screen_br": (963, 848), "CH1": (1197, 1098), "CH2": (1339, 1098),
                     "CH3": (1482, 1098), "CH4": (1625, 1098)}.items():
    u, v = tf(x, y)
    print(name, "x_mm=%.1f z_mm=%.1f" % (u / 4 - 192, 208 - v / 4))
