import numpy as np

from kiara.markers.grid import Grid
from kiara.markers.table_tags import fit_plane
from tests.test_markers import H, LAYOUT, W, corners, project


def make_grid() -> Grid:
    return Grid.from_plane(fit_plane(corners(), (W, H), ref=2))


def test_grid_frame_is_marker_0_towards_marker_1():
    g = make_grid()
    assert np.allclose(g.markers[0]["center"], [0, 0], atol=1e-9)
    assert abs(g.markers[1]["center"][0] - 0.15) < 0.002 and abs(g.markers[1]["center"][1]) < 1e-9
    # LAYOUT has marker 1 along +Y and marker 2 along +X, so in the grid frame marker 2 sits at -Y
    assert np.allclose(g.markers[2]["center"], [0, -0.21], atol=0.002)


def test_pixel_to_grid_from_a_single_marker():
    g = make_grid()
    Hpg = g.pixel_to_grid({3: corners()[3]})
    u, v = project([[0.10, 0.05, 0.0]])[0]  # a table point, in the LAYOUT frame
    p = Hpg @ [u, v, 1.0]
    assert np.allclose(p[:2] / p[2], [0.05, -0.10], atol=0.004)


def test_fit_arm_and_round_trip(tmp_path):
    g = make_grid()
    th, t = np.radians(160), np.array([0.30, 0.05])
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    for i, m in g.markers.items():
        g.samples.append({"label": f"marker {i}", "grid": m["center"], "arm": (R @ m["center"] + t).tolist(), "z": 0.0})
    reg = g.fit_arm()
    assert max(reg["residual_mm"]) < 0.01 and abs(reg["scale"] - 1) < 1e-6
    assert np.allclose(g.to_arm(0.1, -0.05), R @ [0.1, -0.05] + t)
    assert np.allclose(g.to_grid(*g.to_arm(0.1, -0.05)), [0.1, -0.05])
    g.save(tmp_path / "grid.yaml")
    back = Grid.load(tmp_path / "grid.yaml")
    assert back.markers.keys() == g.markers.keys() and np.allclose(back.to_arm(0.1, -0.05), g.to_arm(0.1, -0.05))
    # pixel -> arm through the markers in view
    u, v = project([[0.10, 0.05, 0.0]])[0]
    p = g.pixel_to_arm(corners()) @ [u, v, 1.0]
    assert np.allclose(p[:2] / p[2], R @ [0.05, -0.10] + t, atol=0.002)
    assert LAYOUT[0] == (0.0, 0.0, 0.0)


def test_world_view_keeps_only_the_work_area():
    from kiara.markers.grid import world_view

    g = make_grid()
    img = np.full((H, W, 3), 200, np.uint8)
    v = world_view(img, g, corners())
    assert v.markers == [0, 1, 2, 3]
    inside = project([[0.10, 0.07, 0.0]])[0]  # between the markers
    outside = project([[0.10, 0.40, 0.0]])[0]  # 20 cm beyond markers 1 and 3
    assert v.inside(*inside) and not v.inside(*outside)
    assert np.allclose(v.to_grid(*inside), [0.07, -0.10], atol=0.004)
    cut = v.crop(img)
    x0, y0, x1, y1 = v.box
    assert cut.shape[:2] == (y1 - y0, x1 - x0) and cut.max() == 200 and (cut == 0).any()
    assert world_view(img, g, {}) is None


def test_touch_targets_are_centres_then_corners():
    g = make_grid()
    t = g.targets()
    assert [x["id"] for x in t[:5]] == ["m0", "m1", "m2", "m3", "m0c1"] and len(t) == 20
    g.board = {"pattern": [9, 6], "corners": [[0.05 + 0.025 * c, 0.1 + 0.025 * r] for r in range(6) for c in range(9)]}
    tb = g.targets()
    assert len(tb) == 35 and tb[0]["id"] == "b00" and tb[15]["id"] == "m0"
    assert np.allclose(next(x["grid"] for x in tb if x["id"] == "b83"), [0.05 + 0.2, 0.1 + 0.075])
    by_id = {x["id"]: x["grid"] for x in t}
    assert np.allclose(by_id["m1"], g.markers[1]["center"])
    for k in range(1, 5):  # corners sit half a diagonal of the 80 mm square from the centre
        assert abs(np.linalg.norm(np.subtract(by_id[f"m2c{k}"], by_id["m2"])) - 0.04 * np.sqrt(2)) < 1e-6


def test_yaw_fit_takes_up_a_base_that_reads_its_turn_too_large():
    from kiara.mapping.table_homography import TableMapping
    from kiara.markers.grid import yaw_warp

    g = make_grid()
    th, t, k = np.radians(175), np.array([0.28, 0.20]), 1.08
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    for x in g.targets()[:10]:
        g.samples.append({"target": x["id"], "label": x["label"], "grid": x["grid"],
                          "arm": yaw_warp(R @ x["grid"] + t, k).tolist()})
    reg = g.fit_arm()
    assert reg["model"] == "yaw" and abs(reg["yaw_scale"] - k) < 0.003 and max(reg["residual_mm"]) < 0.5
    assert np.allclose(g.to_arm(0.1, 0.2), yaw_warp(R @ [0.1, 0.2] + t, k), atol=5e-4)
    assert np.allclose(g.to_grid(*g.to_arm(0.1, 0.2)), [0.1, 0.2], atol=1e-9)
    # the installed mapping: pixel -> arm and back, through the homography plus the yaw scale
    m = TableMapping(g.pixel_to_arm(corners()), (W, H), {"yaw_scale": reg["yaw_scale"]})
    u, v = project([[0.10, 0.05, 0.0]])[0]  # LAYOUT point = grid (0.05, -0.10)
    assert np.allclose(m.pixel_to_table(u, v), yaw_warp(R @ [0.05, -0.10] + t, k), atol=0.003)
    assert np.allclose(m.table_to_pixel(*m.pixel_to_table(u, v)), [u, v], atol=1e-6)


def test_rectify_puts_the_work_area_upright_and_maps_points():
    import cv2
    from kiara.markers.grid import world_view

    g = make_grid()
    v = world_view(np.zeros((H, W, 3), np.uint8), g, corners())
    img = np.zeros((H, W, 3), np.uint8)
    flat, M = v.rectify(img, 400)
    x0, y0, x1, y1 = g.roi_box()
    long_side, short_side = max(x1 - x0, y1 - y0), min(x1 - x0, y1 - y0)
    assert flat.shape[1] == 400 and flat.shape[0] in (round(400 * short_side / long_side), round(400 * long_side / short_side))
    # equal steps on the table are equal steps in the flat picture
    pts = np.array([project([[0.05, 0.02 + 0.03 * k, 0.0]])[0] for k in range(4)])
    f = cv2.perspectiveTransform(pts.reshape(-1, 1, 2), M).reshape(-1, 2)
    d = np.linalg.norm(np.diff(f, axis=0), axis=1)
    assert np.allclose(d, d[0], rtol=0.02)
    back = cv2.perspectiveTransform(f.reshape(-1, 1, 2), np.linalg.inv(M)).reshape(-1, 2)
    assert np.allclose(back, pts, atol=1e-6)
