import numpy as np

from kiara.arm_camcal.fit import apply, fit_homography, leave_one_out_mm, object_pixel, static_points
from kiara.arm_camcal.collect import default_grid


def synthetic_H():
    # a plausible camera looking at the table: table (x, y) -> pixel
    return np.array([[-300.0, -900.0, 150.0], [-500.0, 40.0, 220.0], [-1.2, 0.1, 1.0]])


def test_homography_round_trip():
    H_t2p = synthetic_H()
    xy = np.array(default_grid())
    px = apply(H_t2p, xy) + np.random.default_rng(0).normal(0, 0.3, (len(xy), 2))
    H, inl = fit_homography(px, xy)
    assert inl.all()
    assert np.abs(apply(H, px) - xy).max() < 0.003
    assert np.mean(leave_one_out_mm(px, xy)) < 3.0


def test_static_blob_ignored():
    samples = [{"blobs": [{"u": 284.0, "v": 111.0, "area": 30}, {"u": 100.0 + 10 * i, "v": 120.0, "area": 20}]}
               for i in range(5)]
    static = static_points(samples)
    assert len(static) == 1 and abs(static[0][0] - 284) < 1
    assert object_pixel(samples[2], static) == (120.0, 120.0)


def test_grid_is_snake_and_in_reach():
    g = default_grid()
    assert len(g) == 12
    steps = [np.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(g, g[1:])]
    assert max(steps) <= 0.061
