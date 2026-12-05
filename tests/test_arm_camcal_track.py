import numpy as np

from kiara.arm_camcal import track
from kiara.arm_camcal.fit import apply
from kiara.manipulation.pick_place import GRASP_MIN, SQUEEZE, StepLog, grasp

H_T2P = np.array([[-300.0, -900.0, 150.0], [-500.0, 40.0, 220.0], [-1.2, 0.1, 1.0]])  # table -> pixel


def test_predict_needs_four_then_matches():
    xy = [(0.12, -0.1), (0.12, 0.1), (0.22, -0.1), (0.22, 0.1), (0.17, 0.0)]
    px = [tuple(p) for p in apply(H_T2P, np.array(xy))]
    assert track.predict_pixel(px[:3], xy[:3], 0.15, 0.0) is None
    u, v = track.predict_pixel(px, xy, 0.15, 0.05)
    assert np.allclose((u, v), apply(H_T2P, np.array([[0.15, 0.05]]))[0], atol=0.5)


def test_select_gates_far_blobs():
    blobs = [{"u": 285.0, "v": 111.0, "area": 90}, {"u": 150.0, "v": 108.0, "area": 20}]
    assert track.select(blobs, None, 298)["area"] == 90  # no prediction yet: largest
    assert track.select(blobs, (152.0, 110.0), 298)["u"] == 150.0
    assert track.select(blobs, (60.0, 60.0), 298) is None  # nothing near the prediction


class FakeArm:
    def __init__(self, stops_at):
        self.stops_at, self.opening, self.sent = stops_at, 1.0, []

    def gripper(self, g):
        self.sent.append(g)
        self.opening = max(g, self.stops_at)
        return {"motion": {"status": "stalled" if g < self.stops_at else "succeeded"}}

    def state(self):
        return {"gripper": self.opening}


def test_grasp_squeezes_when_holding():
    arm = FakeArm(stops_at=0.19)
    held, grip = grasp(arm, StepLog())
    assert held and abs(grip - 0.19) < 1e-9
    assert arm.sent == [0.0, 0.19 - SQUEEZE]  # presses further, never eases open


def test_grasp_empty():
    arm = FakeArm(stops_at=0.006)
    held, _ = grasp(arm, StepLog())
    assert not held and arm.sent == [0.0] and 0.006 < GRASP_MIN


def test_arc_steps_are_short_and_stay_away_from_the_base():
    import math
    from kiara.manipulation.pick_place import STEP_XY, _arc
    pts = [(0.02, 0.17)] + _arc(0.02, 0.17, 0.12, -0.12)  # PARK -> far right spot
    assert np.allclose(pts[-1], (0.12, -0.12))
    assert max(math.dist(a, b) for a, b in zip(pts, pts[1:])) <= STEP_XY + 1e-9
    assert min(math.hypot(*p) for p in pts) >= min(math.hypot(0.02, 0.17), math.hypot(0.12, -0.12)) - 1e-9


def test_vertical_legs_are_fine_near_the_table_and_coarse_above():
    from kiara.manipulation.pick_place import _heights

    assert _heights(0.06, 0.008) == [0.04, 0.03, 0.02, 0.01, 0.008]
    assert _heights(0.008, 0.06) == [0.018, 0.028, 0.038, 0.058, 0.06]
    assert _heights(0.047, 0.08) == [0.067, 0.08]
    assert _heights(0.05, 0.05) == []
