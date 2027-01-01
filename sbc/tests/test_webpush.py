"""Notifikasi HP (Web Push): payload, syarat = pop-up alarm, antrean, langganan, API, dan kiriman pywebpush asli."""
import asyncio
import base64
import json
import os
import re
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from guardian.bus import Bus
from guardian.config import Config
from guardian.context import AppContext
from guardian.outputs import webpush as wpmod
from guardian.outputs.webpush import POPUP_MIN_SEVERITY, PushError, WebPush, build_payload, shows_popup, valid_endpoint
from guardian.state import State
from guardian.storage.db import Database

WEB = Path(__file__).resolve().parent.parent / "web"
EV = {"id": "abc123", "ts": "2026-12-17T01:02:03+07:00", "type": "weapon", "severity": 2,
      "data": {"label": "pisau", "conf": 0.87, "bpm": 96}, "lat": -7.28, "lon": 112.79, "loc_src": "gps"}


class FakeDb:
    def __init__(self, subs=()):
        self.subs = {s["endpoint"]: dict(s) for s in subs}
        self.settings, self.broken = {}, False

    async def get_setting(self, key, default=None):
        return json.loads(self.settings[key]) if key in self.settings else default

    async def set_setting(self, key, value):
        if self.broken:
            raise OSError("disk penuh")
        self.settings[key] = json.dumps(value)

    async def push_sub_list(self):
        return list(self.subs.values())

    async def push_sub_delete(self, endpoint):
        return self.subs.pop(endpoint, None) is not None

    async def push_sub_upsert(self, endpoint, p256dh, auth, ua, created, device=None):
        self.subs[endpoint] = {"endpoint": endpoint, "p256dh": p256dh, "auth": auth, "ua": ua, "created": created}


def sub(name):
    return {"endpoint": f"https://fcm.googleapis.com/fcm/send/{name}", "p256dh": "k" * 40, "auth": "a" * 16}


def make(tmp_path, db, sender, **cfg):
    c = Config({"webpush": cfg}, tmp_path)
    return WebPush(c, db, tmp_path / "data" / "vapid.pem", sender=sender)


def test_popup_threshold_matches_app_js():
    js = (WEB / "app.js").read_text(encoding="utf-8")
    on_event = js[js.index("function onEvent(ev)"):]
    on_event = on_event[:on_event.index("\n}")]
    assert f"ev.severity >= {POPUP_MIN_SEVERITY}" in on_event, "pop-up di app.js dan push harus memakai syarat yang sama"
    assert shows_popup({"severity": 2}) and shows_popup({"severity": 3})
    assert not shows_popup({"severity": 1}) and not shows_popup({})


def test_payload():
    p = build_payload(EV)
    assert p["title"] == "⚠️ [SENJATA] Terdeteksi senjata tajam" and p["url"] == "/?alarm=abc123"
    assert "Objek: pisau (87%)" in p["body"] and "Detak jantung: 96 bpm" in p["body"]
    assert "Lokasi: -7.28000, 112.79000 (GPS vest)" in p["body"] and "17-12-2026 01:02:03" in p["body"]
    t = build_payload({**EV, "type": "custom", "data": {"title": "Pulang telat", "test": True}, "lat": None})
    assert t["title"] == "📝 [ATURAN] Pulang telat (uji)" and "Lokasi tidak tersedia" in t["body"]
    assert len(json.dumps(p, ensure_ascii=False).encode()) < 3000


def test_valid_endpoint():
    assert valid_endpoint("https://fcm.googleapis.com/fcm/send/x")
    assert valid_endpoint("https://web.push.apple.com/QAbc")
    for bad in ("http://fcm.googleapis.com/x", "https://127.0.0.1/x", "https://localhost/x",
                "https://guardian.local/x", "https://[::1]/x", "file:///etc/passwd", "https://" + "a" * 3000):
        assert not valid_endpoint(bad), bad


def test_vapid_key_created_once(tmp_path):
    a = make(tmp_path, FakeDb(), None)
    b = make(tmp_path, FakeDb(), None)
    raw = base64.urlsafe_b64decode(a.public_key + "=")
    assert a.enabled and len(raw) == 65 and raw[0] == 4 and a.public_key == b.public_key
    assert not make(tmp_path, FakeDb(), None, enabled=False).enabled


def test_on_event_filters_like_popup(tmp_path):
    wp = make(tmp_path, FakeDb(), None)
    assert wp.on_event({**EV, "severity": 1}) is None
    coro = wp.on_event(EV)
    assert asyncio.iscoroutine(coro)
    coro.close()


def test_deliver_gone_and_retry(tmp_path):
    db = FakeDb([sub("ok"), sub("gone"), sub("offline"), sub("bad")])
    calls = []
    down = {"offline"}

    async def sender(s, data):
        name = s["endpoint"].rsplit("/", 1)[1]
        calls.append((name, json.loads(data)["id"]))
        if name == "gone":
            raise PushError("x", 410)
        if name in down:
            raise PushError("jaringan")
        if name == "bad":
            raise PushError("x", 400)
        return 201

    wp = make(tmp_path, db, sender)

    async def main():
        res = await wp.notify(EV)
        assert (res["sent"], res["failed"], res["removed"]) == (1, 2, 1)
        assert sub("gone")["endpoint"] not in db.subs          # 410 -> langganan dihapus
        assert wp.pending == 1                                  # hanya yang layak dicoba ulang (bukan 400)
        calls.clear()
        await wp.retry_once()
        assert calls == [("offline", "abc123")] and wp.pending == 1
        down.clear()
        await wp.retry_once()
        assert wp.pending == 0
        # terlalu lama tidak terkirim -> dibuang
        down.add("offline")
        await wp.notify(EV)
        wp._pending[0]["t"] -= 10 ** 6
        calls.clear()
        await wp.retry_once()
        assert wp.pending == 0 and calls == []
    asyncio.run(main())


def test_queue_survives_restart_db_error_and_wrong_clock(tmp_path):
    """403 = token VAPID bertanggal salah selama jam vest mundur, jadi dicoba lagi."""
    status, got = [403], []

    async def sender(s, data):
        if status[0] != 201:
            raise PushError("x", status[0])
        got.append(json.loads(data)["id"])
        return 201

    async def main():
        db = FakeDb([sub("hp")])
        wp = make(tmp_path, db, sender)
        await wp.notify(EV)
        assert wp.pending == 1
        db.broken = True
        await wp.notify({**EV, "id": "kedua"})                  # database gagal: tetap ada di RAM
        await wp.retry_once()
        assert wp.pending == 2
        db.broken = False
        again = make(tmp_path, db, sender)                      # vest restart
        await again.load()
        assert again.pending == 1
        status[0] = 201
        await again.retry_once()
        assert got == ["abc123"] and again.pending == 0 and await db.get_setting("push_queue") == []
    asyncio.run(main())


def test_bus_event_triggers_push(tmp_path):
    got = []

    async def sender(s, data):
        got.append(json.loads(data)["type"])
        return 201

    async def main():
        bus = Bus()
        bus.bind(asyncio.get_running_loop())
        wp = make(tmp_path, FakeDb([sub("hp")]), sender)
        bus.on("event", wp.on_event)
        bus.publish("event", {**EV, "type": "zone_enter", "severity": 1})   # toast saja, bukan pop-up
        bus.publish("event", {**EV, "type": "panic", "severity": 3})
        bus.publish("event", {**EV, "type": "custom", "severity": 2, "data": {"title": "aturan"}})
        await asyncio.sleep(0.05)
    asyncio.run(main())
    assert got == ["panic", "custom"]


def test_db_push_subs(tmp_path):
    async def main():
        db = Database(tmp_path / "g.db", None)
        await db.init()
        await db.push_sub_upsert("https://e/1", "p1", "a1", "ua", "t")
        await db.push_sub_upsert("https://e/1", "p2", "a2", "ua", "t")   # HP yang sama mendaftar ulang
        rows = await db.push_sub_list()
        assert len(rows) == 1 and rows[0]["p256dh"] == "p2"
        assert await db.push_sub_delete("https://e/1") and not await db.push_sub_delete("https://e/1")
        await db.close()
    asyncio.run(main())


def test_api(tmp_path):
    from guardian.api.main import create_app
    cfg = Config({"storage": {"db": str(tmp_path / "g.db")}}, tmp_path)
    cfg.env["WEB_PASSWORD_HASH"] = ""
    (tmp_path / "web").mkdir()
    db = FakeDb()
    sent = []

    async def sender(s, data):
        sent.append(json.loads(data)["type"])
        return 201
    ctx = AppContext(cfg=cfg, state=State(), bus=None, db=db, snapshots=None)
    ctx.webpush = WebPush(cfg, db, tmp_path / "data" / "vapid.pem", sender=sender)
    body = {"endpoint": "https://fcm.googleapis.com/fcm/send/hp1", "keys": {"p256dh": "B" * 87, "auth": "x" * 22}}
    with TestClient(create_app(ctx)) as c:
        info = c.get("/api/push").json()
        assert info["enabled"] and info["public_key"] == ctx.webpush.public_key and info["devices"] == 0
        assert c.post("/api/push/test", json={}).status_code == 400              # belum ada HP
        assert c.post("/api/push/subscribe", json={**body, "endpoint": "https://10.0.0.1/x"}).status_code == 400
        assert c.post("/api/push/subscribe", json=body).json() == {"ok": True, "devices": 1}
        r = c.post("/api/push/test", json={"endpoint": body["endpoint"]}).json()
        assert r["sent"] == 1 and sent == ["test"]
        assert c.post("/api/push/unsubscribe", json={"endpoint": body["endpoint"]}).json()["devices"] == 0
        ctx.webpush.enabled = False
        assert c.get("/api/push").json()["enabled"] is False
        assert c.post("/api/push/subscribe", json=body).status_code == 503


def _browser_sub(endpoint):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    pub = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    return {"endpoint": endpoint, "p256dh": b64(pub), "auth": b64(os.urandom(16))}


def test_real_pywebpush_send(tmp_path, monkeypatch):
    """Jalur asli pywebpush (enkripsi + tanda tangan VAPID) dengan HTTP tiruan; aud harus per layanan push."""
    import requests

    posts = []
    status = {"web.push.apple.com": 201, "fcm.googleapis.com": 201}

    def fake_post(url, data=None, headers=None, timeout=None, **kw):
        posts.append((url, headers, data))
        r = requests.Response()
        r.status_code = status[url.split("/")[2]]
        return r
    monkeypatch.setattr(requests, "post", fake_post)
    db = FakeDb([_browser_sub("https://fcm.googleapis.com/fcm/send/a"), _browser_sub("https://web.push.apple.com/b")])
    wp = make(tmp_path, db, None, subject="https://contoh.ts.net", ttl_s=600)

    res = asyncio.run(wp.notify(EV))
    assert res["sent"] == 2 and len(posts) == 2
    for url, h, data in posts:
        assert h["Urgency"] == "high" and str(h["ttl"]) == "600" and h["content-encoding"] == "aes128gcm"
        assert b"pisau" not in data                                   # isi terenkripsi
        token = re.search(r"t=([\w-]+\.[\w-]+\.[\w-]+)", h["authorization"]).group(1)
        claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
        assert claims["aud"] == "https://" + url.split("/")[2] and claims["sub"] == "https://contoh.ts.net"
        assert wp.public_key in h["authorization"]

    status["web.push.apple.com"] = 410                                # langganan iPhone kedaluwarsa
    res = asyncio.run(wp.notify(EV))
    assert (res["sent"], res["removed"]) == (1, 1) and len(db.subs) == 1

    def offline(*a, **k):
        raise requests.ConnectionError("tidak ada internet")
    monkeypatch.setattr(requests, "post", offline)
    res = asyncio.run(wp.notify(EV))
    assert res["failed"] == 1 and wp.pending == 1                     # diantrekan, bukan hilang


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    import requests

    def boom(*a, **k):
        raise AssertionError("test tidak boleh mengakses jaringan")
    monkeypatch.setattr(requests, "post", boom)
