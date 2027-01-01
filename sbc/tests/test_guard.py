"""Yang belum masuk tidak boleh mengganggu alarm, menebak password, atau menghabiskan RAM (alamat vest terbuka di internet)."""
import asyncio
import json
import threading
import time

import bcrypt
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from guardian.api import guard
from guardian.bus import Bus
from guardian.child import ChildLink
from guardian.config import Config
from guardian.context import AppContext
from guardian.devices import Devices
from guardian.engine.event_engine import EventEngine
from guardian.state import State
from guardian.storage.db import Database
from guardian.storage.snapshots import SnapshotStore


def build(tmp_path, password=b"rahasia"):
    from guardian.api.main import create_app
    cfg = Config({"storage": {"db": str(tmp_path / "g.db")}, "automation": {"max_sound_mb": 1}}, tmp_path)
    cfg.env.update(WEB_PASSWORD_HASH=bcrypt.hashpw(password, bcrypt.gensalt(4)).decode() if password else "", SESSION_SECRET="uji")
    (tmp_path / "web").mkdir(exist_ok=True)
    state, db, bus = State(), Database(tmp_path / "g.db", cfg.tz), Bus()
    ctx = AppContext(cfg=cfg, state=state, bus=bus, db=db, snapshots=SnapshotStore(tmp_path / "foto"))
    ctx.devices, ctx.child = Devices(db), ChildLink(cfg, state, db)
    ctx.engine = EventEngine(cfg, state, bus, db, ctx.snapshots, None, None, lambda: b"foto")
    return ctx, create_app(ctx)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(guard.asyncio, "sleep", _nap(asyncio.sleep))
    ctx, a = build(tmp_path)
    with TestClient(a) as c:
        c.portal.call(ctx.db.init)
        c.ctx, c.app_ = ctx, a
        yield c
        c.portal.call(ctx.db.close)


def _nap(real):
    async def sleep(s):
        await real(min(s, 0.01))
    return sleep


def login(c, password):
    return c.post("/api/login", json={"password": password})


def test_login_flood_is_refused_and_does_not_delay_alarm(app, monkeypatch):
    auth, busy = app.app_.state.auth, threading.Event()

    def slow(_pw):
        busy.wait(1.5)
        return False
    monkeypatch.setattr(auth, "check_password", slow)
    codes = []
    jobs = [threading.Thread(target=lambda: codes.append(login(app, "salah").status_code)) for _ in range(40)]
    for j in jobs:
        j.start()
    time.sleep(0.3)
    t0 = time.monotonic()
    ev = app.portal.call(app.ctx.engine.emit, "panic", {})
    assert time.monotonic() - t0 < 0.5 and ev["snapshot"]
    busy.set()
    for j in jobs:
        j.join()
    assert codes.count(401) == guard.MAX_TRIES and codes.count(429) == 40 - guard.MAX_TRIES
    monkeypatch.undo()
    assert login(app, "rahasia").status_code == 429                                  # juga yang benar, sampai jendelanya lewat


def test_correct_logins_do_not_count_and_window_expires(app, monkeypatch):
    for _ in range(guard.MAX_TRIES + 3):
        assert login(app, "rahasia").status_code == 200
    for _ in range(guard.MAX_TRIES):
        assert login(app, "salah").status_code == 401
    assert "hotspot" in login(app, "rahasia").json()["detail"]
    now = time.monotonic()
    monkeypatch.setattr(guard.time, "monotonic", lambda: now + guard.WINDOW_S + 1)
    assert login(app, "rahasia").status_code == 200


def test_internet_flood_does_not_lock_hotspot(app):
    from guardian.api.tls import mark_local
    for _ in range(guard.MAX_TRIES):
        login(app, "salah")
    assert login(app, "rahasia").status_code == 429
    home = TestClient(mark_local(app.app_))
    home.portal = app.portal
    assert login(home, "rahasia").status_code == 200


def test_big_body_is_refused_before_reading(app):
    big = b"x" * (guard.ANON_BYTES + 1)
    assert app.post("/api/login", content=big).status_code == 413

    def chunks():                                                                     # tanpa Content-Length
        for _ in range(40):
            yield b'{"password":"' + b"x" * 1000
    assert app.post("/api/login", content=chunks(), headers={"Content-Type": "application/json"}).status_code in (400, 413)
    assert app.post("/api/sounds?name=x", content=big).status_code == 413             # belum masuk
    login(app, "rahasia")
    assert app.post("/api/zones", content=b"x" * (guard.USER_BYTES + 1)).status_code == 413
    with pytest.raises(AttributeError):                                               # lolos sampai ctx.sounds (None di sini)
        app.post("/api/sounds?name=x", content=b"x" * (guard.USER_BYTES + 1))


def test_invalid_body_is_not_echoed(app):
    r = app.post("/api/login", json={"password": "rahasia-panjang" * 20})
    assert r.status_code == 422 and "rahasia-panjang" not in r.text and "password" in r.text


def test_empty_password_refuses_everyone(tmp_path, monkeypatch):
    monkeypatch.delenv("GUARDIAN_NO_LOGIN")
    ctx, a = build(tmp_path, password=None)
    with TestClient(a) as c:
        c.portal.call(ctx.db.init)
        assert c.get("/api/status").status_code == 401 and not c.get("/api/auth").json()["logged_in"]
        r = login(c, "")
        assert r.status_code == 503 and "hash_password" in r.json()["detail"]
        assert c.post("/api/child/pair", json={"password": ""}).status_code == 503
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws/alarm"):
                pass
        c.portal.call(ctx.db.close)


def test_removed_phone_loses_talk_and_listen(app):
    login(app, "rahasia")
    me = app.get("/api/devices").json()["devices"][0]["id"]

    class Talk:
        idle_s, on = 30, False

        async def start(self, rate):
            self.on = True

        async def stop(self):
            self.on = False
            return {}
    app.ctx.talk = Talk()
    with app.websocket_connect("/ws/talk") as ws:
        ws.send_text(json.dumps({"rate": 16000}))
        assert ws.receive_json()["type"] == "ready"
        app.portal.call(app.ctx.devices.remove, me)
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 4401
    for _ in range(50):
        if not app.ctx.talk.on:
            break
        time.sleep(0.02)
    assert not app.ctx.talk.on
