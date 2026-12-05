import numpy as np
import cv2

from kiara.markers.register import register
from kiara.markers.table_tags import MARKER_M, _square, fit_plane

W, H = 298, 224
F = 150.0
K = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1.0]])
# camera 0.36 m above the plane, looking down 45 deg
ang = np.radians(135)
R = np.array([[1, 0, 0], [0, np.cos(ang), -np.sin(ang)], [0, np.sin(ang), np.cos(ang)]])
C = np.array([0.1, -0.35, 0.36])
T = -R @ C


def project(X):
    x = (K @ (R @ np.asarray(X, float).T + T[:, None])).T
    return x[:, :2] / x[:, 2:]


LAYOUT = {0: (0.0, 0.0, 0.0), 1: (0.0, 0.15, 3.0), 2: (0.21, 0.0, -2.0), 3: (0.21, 0.15, 1.0)}


def corners():
    out = {}
    for i, (x, y, a) in LAYOUT.items():
        c, s = np.cos(np.radians(a)), np.sin(np.radians(a))
        sq = (np.array([[c, -s], [s, c]]) @ _square(MARKER_M).T).T + [x, y]
        out[i] = project(np.c_[sq, np.zeros(4)])
    return out


def test_plane_recovers_layout_and_camera():
    p = fit_plane(corners(), (W, H), ref=0)
    assert p.corner_rms_mm < 0.5
    d01 = np.linalg.norm(np.subtract(p.markers[0]["center"], p.markers[1]["center"]))
    d02 = np.linalg.norm(np.subtract(p.markers[0]["center"], p.markers[2]["center"]))
    assert abs(d01 - 0.15) < 0.002 and abs(d02 - 0.21) < 0.002
    assert abs(p.camera["f_px"] - F) / F < 0.03
    assert abs(p.camera["height_m"] - 0.36) < 0.01


def test_register_recovers_rigid_and_height():
    p = fit_plane(corners(), (W, H), ref=0)
    th, t = np.radians(-100), np.array([0.37, -0.03])
    Ra = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    # arm points; the plane frame of the fit is marker 0's frame, which here equals the world plane frame
    arm = np.array([(0.12, -0.12), (0.12, 0.0), (0.2, 0.06), (0.16, -0.06)])
    plane_pts = (Ra.T @ (arm - t).T).T
    h = 0.02
    px = [tuple(project([[x, y, h]])[0]) for x, y in plane_pts]
    reg = register(p, px, [tuple(a) for a in arm])
    assert abs(reg["object_height_m"] - h) <= 0.0025
    assert reg["residual_mm"].max() < 2.0
