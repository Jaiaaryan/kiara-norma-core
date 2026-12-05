import cv2
import numpy as np

from kiara.camcal import intrinsics

W, H = 1280, 720
K = np.array([[900.0, 0, 640], [0, 900.0, 360], [0, 0, 1]])
DIST = np.array([-0.25, 0.08, 0.0, 0.0, 0.0])


def board_points(square=0.025):
    obj = np.zeros((54, 3), np.float32)
    obj[:, :2] = np.mgrid[0:9, 0:6].T.reshape(-1, 2) * square
    return obj


def test_calibrate_recovers_camera(tmp_path, monkeypatch):
    monkeypatch.setattr(intrinsics, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(intrinsics, "CALIB_DIR", tmp_path / "calibration")
    rng = np.random.default_rng(1)
    views = []
    while len(views) < 14:
        rvec = rng.uniform(-0.5, 0.5, 3)
        tvec = np.array([rng.uniform(-0.25, 0.05), rng.uniform(-0.15, 0.05), rng.uniform(0.3, 0.6)])
        px, _ = cv2.projectPoints(board_points(), rvec, tvec, K, DIST)
        px = px.reshape(-1, 2)
        if (px.min(0) > 0).all() and (px.max(0) < [W, H]).all():
            views.append({"file": f"{len(views):03d}.jpg", "corners": px.tolist()})
    d = tmp_path / "data" / "calib" / "world"
    d.mkdir(parents=True)
    (d / "views.json").write_text(__import__("json").dumps({"image_size": [W, H], "views": views}))
    r = intrinsics.calibrate("world")
    assert r["rms_px"] < 0.05
    assert abs(r["fx"] - 900) < 5 and abs(r["cx"] - 640) < 5
    assert abs(r["dist"][0] - DIST[0]) < 0.02
    assert (tmp_path / "calibration" / "world_cam.yaml").exists()
    assert intrinsics.status("world")["calibration"]["n_views"] == 14


def test_capture_finds_a_rendered_board_and_rejects_a_repeat(tmp_path, monkeypatch):
    monkeypatch.setattr(intrinsics, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(intrinsics, "CALIB_DIR", tmp_path / "calibration")
    s = 60
    board = np.full((7 * s + 2 * s, 10 * s + 2 * s), 255, np.uint8)
    for r in range(7):
        for c in range(10):
            if (r + c) % 2 == 0:
                board[s + r * s:s + (r + 1) * s, s + c * s:s + (c + 1) * s] = 0
    img = np.full((H, W, 3), 255, np.uint8)
    img[100:100 + board.shape[0], 300:300 + board.shape[1]] = board[..., None]
    first = intrinsics.capture("wrist", img)
    assert first["saved"] and first["n_views"] == 1 and first["coverage"] > 0
    again = intrinsics.capture("wrist", img)
    assert not again["saved"] and again["n_views"] == 1
    blank = intrinsics.capture("wrist", np.full((H, W, 3), 255, np.uint8))
    assert not blank["saved"]
    assert intrinsics.clear("wrist")["n_views"] == 0
