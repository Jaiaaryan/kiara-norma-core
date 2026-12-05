import http.server
import threading

import cv2
import numpy as np

from kiara.camcal import table_camera as tc
from kiara.camera.client import CameraClient
from kiara.detection import pins
from kiara.mapping.table_homography import TableMapping
from kiara.markers.table_tags import MARKER_M, _square

W, H, F, K1 = 1920, 1080, 1500.0, -0.12
K = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1.0]])
DIST = np.array([K1, 0, 0, 0, 0.0])
C = np.array([0.10, -0.12, 0.50])  # camera 0.5 m above the table, looking down 65 deg
ang = np.radians(155)
R = np.array([[1, 0, 0], [0, np.cos(ang), -np.sin(ang)], [0, np.sin(ang), np.cos(ang)]])
T = -R @ C
LAYOUT = {0: (0.0, 0.0, 90.0), 1: (0.1485, 0.0, 91.0), 2: (0.0, 0.36, 89.0), 3: (0.15, 0.362, 90.5)}
BOARD0 = np.array([0.02, 0.07])  # chessboard corner (0, 0) in the grid frame, columns along +Y


def marker_px():
    out = {}
    for i, (x, y, a) in LAYOUT.items():
        c, s = np.cos(np.radians(a)), np.sin(np.radians(a))
        out[i] = tc.project((np.array([[c, -s], [s, c]]) @ _square(MARKER_M).T).T + [x, y], K, DIST, R, T)
    return out


def checker(keep=lambda c, r: True):
    """Lattice indices and pixels of the board's inner corners; right-handed seen from above."""
    idx = np.array([[c, r] for r in range(6) for c in range(9) if keep(c, r)], float)
    grid = BOARD0 + np.column_stack([-idx[:, 1], idx[:, 0]]) * 0.025  # lattice x along grid +Y, lattice y along -X
    return idx, tc.project(grid, K, DIST, R, T)


def test_fit_recovers_lens_camera_and_layout_from_one_frame():
    img = np.zeros((H, W), np.uint8)
    cam = tc.fit(img, dets=marker_px(), checker=checker())
    assert cam.meta["rms_checker_px"] < 0.05 and cam.meta["rms_markers_px"] < 0.05 and cam.meta["lens_ok"]
    assert abs(cam.K[0, 0] - F) < 5 and abs(cam.dist[0] - K1) < 0.005
    assert np.allclose(cam.centre, C, atol=0.003)
    for i, (x, y, a) in LAYOUT.items():
        assert np.allclose(cam.markers[i]["center"], [x, y], atol=5e-4) and abs(cam.markers[i]["angle_deg"] - a) < 0.1
    assert abs(cam.meta["sheet_pair_mm"]["0-1"] - 148.5) < 0.3
    # all 54 corners in the grid frame, on a 25 mm lattice
    b = np.array(cam.board)
    assert b.shape == (6, 9, 2) and np.allclose(np.linalg.norm(b[0, 1] - b[0, 0]), 0.025, atol=2e-4)
    # a pixel maps to the point seen there, at table level and 18 mm above it
    for z in (0.0, 0.018):
        px = tc.project([[0.07, 0.2]], K, DIST, R, T, z)
        assert np.allclose(cam.to_grid(px, z), [[0.07, 0.2]], atol=5e-4)
        assert np.allclose(cam.to_pixel([[0.07, 0.2]], z), px, atol=0.3)


def test_fit_with_a_covered_board_and_a_given_lens(tmp_path):
    part = checker(lambda c, r: not (2 <= c <= 5 and 1 <= r <= 3))  # the middle of the board is hidden
    cam = tc.fit(np.zeros((H, W), np.uint8), dets=marker_px(), checker=part, lens=(K, DIST))
    assert cam.meta["checker_corners"] == 42 and cam.meta["lens"] == "multi-view calibration"
    assert np.allclose(cam.centre, C, atol=1e-3) and cam.board is not None
    cam.save(tmp_path / "cam.yaml")
    back = tc.TableCamera.load(tmp_path / "cam.yaml")
    assert np.allclose(back.R, cam.R) and back.markers.keys() == cam.markers.keys()
    # the pose now, from two markers, with the camera moved 1 cm
    corners = {i: (np.array([[np.cos(np.radians(a)), -np.sin(np.radians(a))], [np.sin(np.radians(a)), np.cos(np.radians(a))]])
                   @ _square(MARKER_M).T).T + [x, y] for i, (x, y, a) in LAYOUT.items()}
    T2 = -R @ (C + [0.01, 0, 0])
    dets = {i: tc.project(corners[i], K, DIST, R, T2) for i in (1, 2)}
    R3, t3, used = back.pose(dets, corners)
    assert used == [1, 2] and np.allclose(-R3.T @ t3, C + [0.01, 0, 0], atol=1e-3)
    assert back.pose({1: dets[1]}, corners)[2] == []  # one marker: the calibrated pose


def test_find_checker_on_a_partly_covered_board_seen_at_a_slant():
    sq = 60
    board = np.full((7 * sq + 200, 10 * sq + 200), 255, np.uint8)
    for r in range(7):
        for c in range(10):
            if (r + c) % 2 == 0:
                board[100 + r * sq:100 + (r + 1) * sq, 100 + c * sq:100 + (c + 1) * sq] = 0
    cv2.rectangle(board, (100 + 3 * sq + 10, 100 + 2 * sq + 10), (100 + 6 * sq - 10, 100 + 5 * sq - 10), 128, -1)
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [800, 0], [800, 620], [0, 620]]),
                                    np.float32([[330, 240], [950, 250], [1080, 640], [190, 620]]))
    img = cv2.GaussianBlur(cv2.warpPerspective(board, M, (1280, 720), borderValue=255), (5, 5), 0)
    idx, pts = tc.find_checker(img)
    assert len(idx) >= 40  # 54 corners, 16 of them under the grey patch or on its edge
    true = cv2.perspectiveTransform(np.float32([[[100 + c * sq, 100 + r * sq] for r in range(1, 7) for c in range(1, 10)]]), M)[0]
    assert np.linalg.norm(pts[:, None] - true[None], axis=2).min(1).max() < 1.0  # every corner found is a real one
    H_, _ = cv2.findHomography(idx, pts)
    assert np.linalg.det(H_[:2, :2]) < 0  # right-handed seen from above


def _mapping(**meta):
    """Arm frame = grid frame turned 180 deg and shifted, as fitted by teach; H from four table points."""
    th, t = np.radians(180), np.array([0.30, 0.20])
    Rr = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    g = np.array([[0, 0], [0.15, 0], [0, 0.36], [0.15, 0.36]], float)
    Hm, _ = cv2.findHomography(tc.project(g, K, np.zeros(5), R, T), g @ Rr.T + t)
    R3 = np.eye(3)
    R3[:2, :2] = Rr
    Ra = R @ R3.T
    ta = T - Ra @ np.r_[t, 0]
    return Rr, t, Ra, ta, TableMapping(Hm, (W, H), meta)


def test_mapping_corrects_height_with_the_camera_centre():
    Rr, t, Ra, ta, plain = _mapping()
    m = TableMapping(plain.H, (W, H), {"camera_centre": (-Ra.T @ ta).tolist(), "yaw_scale": 1.05})
    assert m.height_aware and not plain.height_aware
    top = np.array([0.21, 0.02])  # arm point (true bearings) 18 mm above the table
    px = tc.project([top], K, np.zeros(5), Ra, ta, 0.018)[0]
    from kiara.markers.grid import yaw_warp
    assert np.allclose(m.pixel_to_table(*px, z=0.018), yaw_warp(top, 1.05), atol=2e-4)
    assert np.linalg.norm(np.subtract(m.pixel_to_table(*px), yaw_warp(top, 1.05))) > 0.005  # without the height
    assert np.allclose(m.table_to_pixel(*m.pixel_to_table(*px, z=0.018), z=0.018), px, atol=1e-3)
    try:
        plain.pixel_to_table(*px, z=0.018)
        assert False
    except ValueError:
        pass


def test_mapping_with_a_lens_model_and_pins_in_the_top_view():
    Rr, t, Ra, ta, _ = _mapping()
    m = TableMapping(np.eye(3), (W, H), {"camera_model": {"K": K.tolist(), "dist": DIST.tolist(), "R": Ra.tolist(), "t": ta.tolist()}})
    px = tc.project([[0.21, 0.02]], K, DIST, Ra, ta, 0.018)[0]
    assert np.allclose(m.pixel_to_table(*px, z=0.018), [0.21, 0.02], atol=2e-4)
    # a dark green board top 18 mm up with three bright pads 5 mm apart, as the camera sees it
    img = np.full((H, W, 3), 235, np.uint8)
    quad = tc.project([[0.19, 0.0], [0.23, 0.0], [0.23, 0.04], [0.19, 0.04]], K, DIST, Ra, ta, 0.018)
    cv2.fillConvexPoly(img, np.round(quad).astype(np.int32), (40, 90, 30))
    pads = [(0.205, 0.015), (0.210, 0.015), (0.215, 0.015)]
    for p in pads:
        ring = [(p[0] + 0.0008 * np.cos(a), p[1] + 0.0008 * np.sin(a)) for a in np.linspace(0, 6.3, 16)]
        cv2.fillConvexPoly(img, np.round(tc.project(ring, K, DIST, Ra, ta, 0.018)).astype(np.int32), (200, 215, 225))
    view = m.top_view(img, 0.21, 0.02, 0.03, z=0.018)
    assert view.img.shape[:2] == (240, 240)
    found = [f for f in pins.features(view) if f["kind"] == "metal"]
    assert len(found) == 3
    s = pins.snap(view, 0.2108, 0.0158, radius_mm=2.0)
    assert s["snapped"] and np.allclose([s["x"], s["y"]], pads[1], atol=4e-4)
    assert not pins.snap(view, 0.222, 0.03, radius_mm=1.0)["snapped"]
    assert pins.draw_grid(view, 600, marks=[pads[1]]).shape == (600, 600, 3)


def test_world_camera_from_a_snapshot_url():
    ok, jpg = cv2.imencode(".jpg", np.full((90, 160, 3), 77, np.uint8))

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.end_headers()
            self.wfile.write(jpg.tobytes())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        cam = CameraClient(world_url=f"http://127.0.0.1:{srv.server_port}/shot.jpg", world_video_url="")
        img = cam.grab("world")
        assert img.shape == (90, 160, 3) and abs(int(img[40, 80, 0]) - 77) <= 2
    finally:
        srv.shutdown()
