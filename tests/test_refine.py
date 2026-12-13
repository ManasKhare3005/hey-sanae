"""sanae.avatar.refine: the body push (no model file needed)."""
import numpy as np

from sanae.avatar import refine


def test_push_is_radial_and_follows_the_profile():
    head, tail = np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.5, 0.0])      # a thigh pointing down
    prof = (1.3, 1.2, 1.0)
    v = np.array([[0.1, 1.0, 0.0], [0.1, 0.75, 0.0], [0.0, 0.5, 0.1]])
    d = refine._push(v, head, tail, prof)
    assert np.allclose(d[:, 1], 0)                                        # never along the bone
    assert np.allclose(d[0], [0.03, 0, 0]) and np.allclose(d[1], [0.02, 0, 0]) and np.allclose(d[2], 0)


def test_bone_key():
    assert refine._key("leftUpperLeg") == "UpperLeg" and refine._key("hips") == "hips"
