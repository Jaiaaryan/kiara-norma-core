import numpy as np

from kiara.visual_servo.wrist_center import REF_PX, to_ref_frame


def test_ref_frame_same_for_4x3_and_16x9_modes():
    # REF_PX in the 298x224 frame, as it appears in 1440x1080 (4:3) and in 1920x1080 (+240 columns each side)
    s = 1080 / 224
    u43, v = REF_PX[0] * s, REF_PX[1] * s
    assert np.allclose(to_ref_frame(u43, v, 1440, 1080), REF_PX, atol=0.6)
    assert np.allclose(to_ref_frame(u43 + 240, v, 1920, 1080), REF_PX, atol=0.6)
    assert np.allclose(to_ref_frame(*REF_PX, 298, 224), REF_PX, atol=0.6)
