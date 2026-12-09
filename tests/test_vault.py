import hashlib
import hmac
import json

import pytest

from sanae import vault as V
from sanae.vault import Vault, VaultError, capture, vault_route


class FakeHello:
    """Deterministic like Hello's RSA PKCS#1 v1.5 signature; a new key (reset Windows) signs differently."""

    def __init__(self, secret=b"tpm-key-1"):
        self.secret, self.signs = secret, 0

    def create(self):
        pass

    def sign(self, data):
        self.signs += 1
        return hmac.new(self.secret, data, hashlib.sha256).digest() * 8


@pytest.fixture(autouse=True)
def cheap_scrypt(monkeypatch):
    real = V._recovery_key
    monkeypatch.setattr(V, "_recovery_key", lambda code, salt: hashlib.sha256(
        __import__("re").sub(r"[^A-Z0-9]", "", code.upper()).encode() + salt).digest())
    yield real


def test_vault_locks_values_behind_hello_and_recovery(tmp_path):
    hello = FakeHello()
    v = Vault(tmp_path / "vault.json", hello)
    assert not v.ready
    with pytest.raises(VaultError):
        v.put("wifi password", "x")
    code = v.setup()
    assert v.ready and len(code) == 35
    signs = hello.signs
    saved = v.put("wifi password", "hunter2zz")
    assert hello.signs == signs                                   # saving needs no face check
    raw = (tmp_path / "vault.json").read_text()
    assert "hunter2zz" not in raw and "wifi password" in raw      # the label isn't secret, the value is
    assert v.reveal(saved["id"]) == ("wifi password", "hunter2zz") and hello.signs == signs + 1
    assert v.put("Wifi Password", "new-one")["replaced"] and len(v.items()) == 1

    other = Vault(tmp_path / "vault.json", FakeHello(b"someone-else"))
    with pytest.raises(VaultError):
        other.reveal(saved["id"])                                 # a copy of the file is useless without the key
    assert other.reveal(saved["id"], recovery_code=code.lower())[1] == "new-one"
    with pytest.raises(VaultError):
        other.reveal(saved["id"], recovery_code="AAAAA-BBBBB-CCCCC-DDDDD-EEEEE-FFFFF")
    other.rekey(code)                                             # new laptop: locked to its Hello now
    assert other.reveal(saved["id"])[1] == "new-one"

    data = json.loads(raw)                                        # swapping labels between items breaks them
    v.put("bank pin", "8812")
    data = json.loads((tmp_path / "vault.json").read_text())
    data["items"][0]["label"], data["items"][1]["label"] = data["items"][1]["label"], data["items"][0]["label"]
    (tmp_path / "vault.json").write_text(json.dumps(data))
    with pytest.raises(VaultError):
        other.reveal(data["items"][0]["id"])
    assert v.delete(data["items"][0]["id"]) and len(v.items()) == 1


def test_what_she_hears_goes_to_the_right_vault_tool(tmp_path):
    assert capture("remember my wifi password is hunter2zz") == ("wifi password", "hunter2zz")
    assert capture("save my bank pin 8812 please") == ("bank pin", "8812")
    assert capture("keep my locker code: 4412 in the vault") == ("locker code", "4412")
    assert capture('store my netflix password "blue heron 7"') == ("netflix password", "blue heron 7")
    assert capture("put this in the vault: my locker combo is 12-34-56") == ("locker combo", "12-34-56")
    assert capture("remember my exam is on friday") is None

    v = Vault(tmp_path / "vault.json", FakeHello())
    assert vault_route("set up my vault", v) == ("vault_setup", {})
    assert vault_route("remember my wifi password is hunter2zz", v) == ("vault_save", {"label": "wifi password"})
    assert v.pending == ("wifi password", "hunter2zz")
    v.pending = None
    assert vault_route("my bank pin is 8812", v) is None and v.pending is None    # just said, not to keep
    assert vault_route("what's my wifi password?", v) is None                     # nothing in it yet
    v.setup()
    v.put("wifi password", "hunter2zz")
    v.put("bank pin", "8812")
    assert vault_route("what's my wifi password?", v) == ("vault_show", {"label": "wifi password"})
    assert vault_route("I forgot the wifi password", v) == ("vault_show", {"label": "wifi password"})
    assert vault_route("tell me my bank pin", v) == ("vault_show", {"label": "bank pin"})
    assert vault_route("delete my bank pin from the vault", v) == ("vault_delete", {"label": "bank pin"})
    assert vault_route("what's in my vault?", v) == ("vault_list", {})
    assert vault_route("the wifi is slow today", v) is None
    assert vault_route("what's the weather?", v) is None


def test_saving_through_her_never_shows_the_value_to_the_model(tmp_path):
    from tests.test_sanae import FakeLLM, make_agent, make_registry

    from sanae.secrets_guard import MARK, redact
    from sanae.tools import vault as vault_tools

    llm = FakeLLM([])
    reg = make_registry(tmp_path, llm)
    v = Vault(tmp_path / "vault.json", FakeHello())
    v.setup()
    reg.context.vault = v
    vault_tools.register(reg)
    opened = []
    V_open = V.open_window
    V.open_window = lambda action, iid="": opened.append((action, iid))
    try:
        agent = make_agent(reg, llm)
        reply = agent.handle("remember my locker combo is 12-34-56 in the vault")
        assert "Locked your locker combo in the vault" in reply and llm.calls == []   # no model call at all
        assert "12-34-56" not in json.dumps(agent.history) and redact("combo 12-34-56 again") == f"combo {MARK} again"
        assert v.pending is None and len(v.items()) == 1
        reply = agent.handle("what's my locker combo?")
        assert "laptop screen" in reply and opened == [("show", v.items()[0]["id"])] and "12-34-56" not in reply
        assert "locker combo" in reg.run("vault_list", {})
    finally:
        V.open_window = V_open


def _phone_open(priv, box):
    import base64

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    k = priv.decrypt(base64.b64decode(box["wk"]), padding.OAEP(mgf=padding.MGF1(hashes.SHA1()),
                                                                algorithm=hashes.SHA256(), label=None))
    return AESGCM(k).decrypt(base64.b64decode(box["nonce"]), base64.b64decode(box["ct"]), box["aad"].encode()).decode()


def test_a_linked_phone_opens_items_itself_and_the_api_never_shows_a_value(tmp_path, monkeypatch):
    import base64

    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    from tests.test_sanae import LOCAL, api_client

    phone = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    der = phone.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    hello = FakeHello()
    v = Vault(tmp_path / "vault.json", hello)
    v.setup()
    old = v.put("wifi password", "hunter2zz")

    windows = []
    monkeypatch.setattr(V, "open_window", lambda action, arg="": windows.append((action, arg)))
    client, rt = api_client(token="t0k")
    rt.ctx.vault = v
    from fastapi.testclient import TestClient

    remote = TestClient(client.app, client=("100.64.0.7", 5000), base_url="http://100.64.0.2:8765")
    hdr = {"Authorization": "Bearer t0k"}

    got = remote.post("/api/vault/link", json={"public_key": base64.b64encode(der).decode(), "name": "Pixel"}, headers=hdr).json()
    assert got["code"] == V.link_code(der) and windows[-1] == ("link", got["kid"])
    assert remote.get(f"/api/vault/items/{old['id']}/sealed", params={"kid": got["kid"]}, headers=hdr).status_code == 404
    v.approve_link(got["kid"])                                 # the laptop window, after Hello
    assert remote.get("/api/vault", params={"kid": got["kid"]}, headers=hdr).json()["linked"]
    box = remote.get(f"/api/vault/items/{old['id']}/sealed", params={"kid": got["kid"]}, headers=hdr).json()
    assert "hunter2zz" not in str(box) and _phone_open(phone, box) == "hunter2zz"   # sealed at link time

    new = remote.post("/api/vault/items", json={"label": "bank pin", "value": "8812"}, headers=hdr).json()
    box = remote.get(f"/api/vault/items/{new['id']}/sealed", params={"kid": got["kid"]}, headers=hdr).json()
    assert _phone_open(phone, box) == "8812"                   # sealed for the phone as it's saved
    assert "8812" not in str(client.get("/api/vault").json())

    # the laptop-only buttons
    assert remote.post(f"/api/vault/show/{new['id']}", headers=hdr).status_code == 403
    assert remote.delete(f"/api/vault/items/{new['id']}", headers=hdr).status_code == 403
    assert remote.delete(f"/api/vault/phones/{got['kid']}", headers=hdr).status_code == 403
    assert client.post(f"/api/vault/show/{new['id']}").status_code == 200 and windows[-1] == ("show", new["id"])
    assert client.delete(f"/api/vault/phones/{got['kid']}").status_code == 200
    assert remote.get(f"/api/vault/items/{new['id']}/sealed", params={"kid": got["kid"]}, headers=hdr).status_code == 404
    assert client.delete(f"/api/vault/items/{new['id']}").status_code == 200 and len(v.items()) == 1

    # someone with only the token can ask to link, but it waits for the face at the laptop
    thief = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
    t = remote.post("/api/vault/link", json={"public_key": base64.b64encode(
        thief.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).decode()}, headers=hdr).json()
    assert remote.get(f"/api/vault/items/{old['id']}/sealed", params={"kid": t["kid"]}, headers=hdr).status_code == 404
    with pytest.raises(VaultError):
        Vault(tmp_path / "vault.json", FakeHello(b"not-the-owner")).approve_link(t["kid"])
    assert remote.post("/api/vault/link", json={"public_key": "bm90IGEga2V5"}, headers=hdr).status_code == 400
