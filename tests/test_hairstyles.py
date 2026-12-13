"""Her hairstyles: the saved choice and the smooth styles' weights (no model file needed)."""
import json

import numpy as np

from sanae.avatar import hairstyle
from sanae.avatar import hairstyles


def test_choice_prefers_the_saved_one(tmp_path):
    f = tmp_path / "look.json"
    assert hairstyle({}, f) == "long"
    assert hairstyle({"hair": "smooth"}, f) == "smooth"
    f.write_text(json.dumps({"hair": "bun"}))
    assert hairstyle({"hair": "smooth"}, f) == "bun"
    f.write_text("not json")
    assert hairstyle({"hair": "smooth"}, f) == "smooth"


def test_weights_hand_over_from_head_to_chest():
    slot = {"J_Bip_C_Head": 5, "J_Bip_C_Neck": 4, "J_Bip_C_UpperChest": 3}
    P = np.array([[0, 1.5, 0], [0, 1.30, 0], [0, 1.1, 0]], float)
    J, W = hairstyles._body_weights(P, slot)
    assert np.allclose(W.sum(1), 1)
    assert W[0, 0] == 1 and W[2, 2] == 1 and W[1, 1] > 0.4
    assert (J[:, :3] == [5, 4, 3]).all()
