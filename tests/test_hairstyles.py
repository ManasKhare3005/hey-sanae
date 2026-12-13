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


def test_wardrobe_pick_is_saved_and_checked(tmp_path):
    from sanae.avatar import save_worn, worn
    f = tmp_path / "look.json"
    save_worn("hair", "smooth", f)
    save_worn("outfit", "summer-dress", f)
    save_worn("shoes", "boots", f)                  # unknown kind: ignored
    save_worn("hair", "../evil", f)                 # not a plain name: ignored
    save_worn("extra", "catears", f)
    assert worn({}, f) == {"hair": "smooth", "outfit": "summer-dress", "extra": "catears"}


def test_hair_sunk_into_the_face_is_pushed_out():
    Q = np.array([[x, y, 0.0] for x in np.linspace(-0.05, 0.05, 11) for y in np.linspace(1.35, 1.45, 11)])
    N = np.tile([0.0, 0.0, -1.0], (len(Q), 1))       # her face looks toward -z
    P = np.array([[0, 1.40, 0.004], [0.01, 1.40, -0.002], [0, 1.41, -0.05]])   # two sunk, one well away
    tri = np.array([[0, 1, 2]])
    out = hairstyles.clear_face(P, tri, Q, N, gap=0.003)
    assert (out[:, 2] <= -0.003 + 1e-9).all()
    assert np.isclose(out[2, 2], -0.05)              # away from her face: untouched


def test_phones_lift_reads_the_measured_scale(tmp_path, monkeypatch):
    monkeypatch.setattr(hairstyles, "FOLDER", tmp_path)
    (tmp_path / "bun.json").write_text('{"phones": 1.12}')
    (tmp_path / "bad.json").write_text("not json")
    assert hairstyles.phones_lift("bun") == 1.12
    assert hairstyles.phones_lift("bad") == 1.0
    assert hairstyles.phones_lift("missing") == 1.0
