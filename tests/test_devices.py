"""Other devices (the old laptop): ask -> code -> approved here with Hello -> own key, removable."""
import time

from fastapi.testclient import TestClient

from sanae import devices_api
from sanae.devices import Devices
from test_sanae import api_client

REMOTE = ("100.98.93.26", 50000)
TS = "https://max.tail1234.ts.net"


def setup(tmp_path, monkeypatch, ok=True):
    client, rt = api_client(token="phone-token-0123456789abcdef")
    rt.devices = Devices(tmp_path / "devices.json")
    rt.token_file = str(tmp_path / "phone_token.txt")
    monkeypatch.setattr(devices_api, "hello_check", lambda name, code: ok)
    monkeypatch.setenv("SANAE_LAB", "1")
    far = TestClient(client.app, client=REMOTE, base_url=TS)
    return client, rt, far


def wait(pred, s=2.0):
    end = time.time() + s
    while time.time() < end and not pred():
        time.sleep(0.02)
    return pred()


def pair(client, far, name="Old laptop", secret="s" * 24):
    asked = far.post("/api/devices/request", json={"name": name, "kind": "laptop", "secret": secret}).json()
    assert len(asked["code"]) == 6
    pending = client.get("/api/devices").json()["requests"]
    assert [(r["name"], r["code"]) for r in pending] == [(name, asked["code"])]
    assert client.post(f"/api/devices/request/{asked['id']}/approve").json()["checking"]
    return asked


def test_a_new_device_gets_its_own_key_after_approval(tmp_path, monkeypatch):
    client, rt, far = setup(tmp_path, monkeypatch)
    assert far.get("/api/state").status_code == 401
    assert far.get("/api/ping").status_code == 200                 # open: the page checks whether it's paired
    asked = pair(client, far)
    assert far.get(f"/api/devices/request/{asked['id']}", params={"secret": "x" * 24}).json() == {"status": "unknown"}
    assert wait(lambda: rt.devices.list())
    got = far.get(f"/api/devices/request/{asked['id']}", params={"secret": "s" * 24})
    assert got.json()["status"] == "approved" and "sanae_device" in got.headers["set-cookie"]
    assert "HttpOnly" in got.headers["set-cookie"] and "samesite=strict" in got.headers["set-cookie"].lower()
    key = got.json()["token"]
    again = far.get(f"/api/devices/request/{asked['id']}", params={"secret": "s" * 24}).json()
    assert "token" not in again                                      # collected once
    assert far.get("/api/state", headers={"Authorization": f"Bearer {key}"}).status_code == 200
    # the browser's cookie: reads work, writes need Sanae's own page as the origin
    jar = {"sanae_device": key}
    browser = TestClient(client.app, client=REMOTE, base_url=TS, cookies=jar)
    assert browser.get("/api/state").status_code == 200
    host = TS.split("//")[1]
    assert browser.post("/api/command", json={"text": "hi"}, headers={"Origin": "https://evil.example"}).status_code == 401
    r = browser.post("/api/command", json={"text": "hi"}, headers={"Origin": TS, "Host": host})
    assert r.status_code == 200
    # what it may not do: laptop-only things
    assert far.get("/api/devices", headers={"Authorization": f"Bearer {key}"}).status_code == 403
    assert far.get("/api/pair", headers={"Authorization": f"Bearer {key}"}).status_code == 403
    # removed -> refused at once
    did = rt.devices.list()[0]["id"]
    assert client.delete(f"/api/devices/{did}").json()["ok"]
    assert far.get("/api/state", headers={"Authorization": f"Bearer {key}"}).status_code == 401


def test_a_failed_face_check_denies_and_asking_is_limited(tmp_path, monkeypatch):
    client, rt, far = setup(tmp_path, monkeypatch, ok=False)
    asked = pair(client, far)
    assert wait(lambda: far.get(f"/api/devices/request/{asked['id']}", params={"secret": "s" * 24}).json()["status"] == "denied")
    assert rt.devices.list() == []
    assert far.post("/api/devices/request/x/approve").status_code == 403         # approving: laptop only
    for i in range(3):
        far.post("/api/devices/request", json={"name": f"d{i}", "secret": "s" * 24})
    assert far.post("/api/devices/request", json={"name": "d4", "secret": "s" * 24}).status_code == 429
    assert far.post("/api/devices/request", json={"name": "short", "secret": "abc"}).status_code in (400, 429)


def test_removing_the_phone_makes_a_new_qr_token(tmp_path, monkeypatch):
    client, rt, far = setup(tmp_path, monkeypatch)
    old = rt.token
    assert far.get("/api/state", headers={"Authorization": f"Bearer {old}"}).status_code == 200
    assert client.get("/api/devices").json()["devices"][0]["id"] == "phone"
    assert client.delete("/api/devices/phone").json()["repair"]
    assert rt.token != old and len(rt.token) >= 40
    assert far.get("/api/state", headers={"Authorization": f"Bearer {old}"}).status_code == 401


def test_the_client_finds_the_sanae_laptop_on_tailscale():
    from sanae.client import pick_peer

    status = {"Peer": {"a": {"HostName": "laptop-ss0a558l", "DNSName": "laptop-ss0a558l.tail1234.ts.net."},
                       "b": {"HostName": "Max", "DNSName": "max.tail1234.ts.net."}}}
    assert pick_peer(status, "max") == "https://max.tail1234.ts.net"
    assert pick_peer(status, "desktop") is None


def test_a_tunnel_on_this_laptop_is_not_this_laptop():
    from sanae import remote

    h = {"host": "127.0.0.1:8765"}
    assert remote.is_local("127.0.0.1", h, 50001, 8765, peer=lambda c, s: "msedge.exe")
    assert remote.is_local("127.0.0.1", h, 50001, 8765, peer=lambda c, s: None)        # unknown: as before
    for tunnel in ("ssh.exe", "ngrok.exe", "cloudflared.exe", "svchost.exe", "tailscaled.exe"):
        assert not remote.is_local("127.0.0.1", h, 50001, 8765, peer=lambda c, s, t=tunnel: t), tunnel
