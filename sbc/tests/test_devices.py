"""Login per HP: undangan, hak pemantau, pencabutan yang langsung berlaku, dan langganan notifikasi yang ikut terhapus."""
import bcrypt
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from guardian.bus import Bus
from guardian.child import ChildLink
from guardian.config import Config
from guardian.context import AppContext
from guardian.devices import INVITE_TRIES, Devices, guess_name
from guardian.engine.event_engine import EventEngine
from guardian.state import State
from guardian.storage.db import Database


@pytest.fixture
def app(tmp_path):
    from guardian.api.main import create_app
    cfg = Config({"storage": {"db": str(tmp_path / "g.db")}}, tmp_path)
    cfg.env.update(WEB_PASSWORD_HASH=bcrypt.hashpw(b"rahasia", bcrypt.gensalt(4)).decode(), SESSION_SECRET="uji")
    (tmp_path / "web").mkdir()
    ctx = AppContext(cfg=cfg, state=State(), bus=Bus(), db=Database(tmp_path / "g.db", cfg.tz), snapshots=None)
    ctx.devices, ctx.child = Devices(ctx.db), ChildLink(cfg, ctx.state, ctx.db)
    ctx.engine = EventEngine(cfg, ctx.state, ctx.bus, ctx.db, None, None, None, lambda: None)
    a = create_app(ctx)
    with TestClient(a) as c:
        c.portal.call(ctx.db.init)
        c.ctx, c.app_ = ctx, a
        yield c
        c.portal.call(ctx.db.close)


def other(c):
    """HP lain: cookie sendiri, server sama."""
    o = TestClient(c.app_)
    o.portal = c.portal
    return o


def login(c, password="rahasia", name="HP Ibu"):
    return c.post("/api/login", json={"password": password, "name": name})


def test_invite_gives_limited_role_and_works_once(app):
    assert app.get("/api/devices").status_code == 401
    assert login(app, "salah").status_code == 401
    assert login(app).status_code == 200
    inv = app.post("/api/devices/invite", json={"role": "monitor"}).json()
    guru = other(app)
    assert login(guru, f"{inv['code'][:4]} {inv['code'][4:]}", "HP Guru").status_code == 200
    assert login(other(app), inv["code"]).status_code == 401                       # sekali pakai
    me = guru.get("/api/auth").json()
    assert me["logged_in"] and me["device"]["role"] == "monitor" and me["device"]["name"] == "HP Guru"
    assert guru.get("/api/events").status_code == 200 and guru.post("/api/events/x/ack").status_code == 404
    for method, path in (("put", "/api/settings"), ("post", "/api/zones"), ("delete", "/api/zones/1"), ("put", "/api/automation"),
                         ("post", "/api/devices/invite"), ("delete", f"/api/devices/{me['device']['id']}"),
                         ("delete", "/api/child"), ("post", "/api/test/event")):
        assert getattr(guru, method)(path).status_code in (403, 404), path
    assert guru.delete("/api/child").status_code == 403
    with pytest.raises(WebSocketDisconnect) as e, guru.websocket_connect("/ws/listen"):
        pass
    assert e.value.code == 4403                                                     # tidak bisa diam-diam mendengar
    names = [(p["name"], p["role"], p["me"]) for p in app.get("/api/devices").json()["phones"]]
    assert names == [("HP Ibu", "admin", True), ("HP Guru", "monitor", False)]


def test_child_code_only_pairs_child(app):
    login(app)
    code = app.post("/api/devices/invite", json={"role": "child"}).json()["code"]
    assert login(other(app), code).status_code == 401
    assert other(app).post("/api/child/pair", json={"password": code, "name": "HP Budi"}).status_code == 200
    assert other(app).post("/api/child/pair", json={"password": code}).status_code == 403
    assert app.ctx.state.value("child", "name") == "HP Budi"


def test_wrong_codes_burn_all_invites(app):
    login(app)
    code = app.post("/api/devices/invite", json={}).json()["code"]
    wrong = f"{(int(code) + 1) % 10 ** 8:08d}"
    assert all(app.ctx.devices.redeem(wrong) is None for _ in range(INVITE_TRIES))
    assert app.ctx.devices.redeem(code) is None


def test_revoke_applies_immediately_and_survives_restart(app):
    login(app)
    hp = other(app)
    login(hp, name="HP Ayah")
    id_ = hp.get("/api/auth").json()["device"]["id"]
    app.portal.call(app.ctx.db.push_sub_upsert, "https://x/1", "p", "a", "", "", id_)
    app.portal.call(app.ctx.db.push_sub_upsert, "https://x/lama", "p", "a", "", "")
    with hp.websocket_connect("/ws/alarm") as ws:
        assert [ws.receive_json()["type"] for _ in range(2)] == ["hello", "yolo"]
        seen = next(p for p in app.get("/api/devices").json()["phones"] if p["id"] == id_)
        assert seen["online"] and seen["alarm"] and not seen["viewing"]
        assert app.delete(f"/api/devices/{id_}").status_code == 200
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 4401
    a = hp.get("/api/auth").json()
    assert (a["logged_in"], a["revoked"]) == (False, True) and hp.get("/api/status").status_code == 401
    assert [s["endpoint"] for s in app.portal.call(app.ctx.db.push_sub_list)] == ["https://x/lama"]
    assert app.get("/api/devices").json()["old_push"] == 1
    assert app.delete("/api/devices/old").status_code == 200 and not app.portal.call(app.ctx.db.push_sub_list)

    again = Devices(app.ctx.db)
    app.portal.call(again.load)
    assert [p["name"] for p in again.view(None)] == ["HP Ibu"]
    app.cookies.set("guardian_session", app.app_.state.auth.serializer.dumps({"u": "user"}))   # cookie versi lama
    assert app.get("/api/auth").json() == {"auth_required": True, "logged_in": False, "revoked": False, "device": None}


def test_role_change_own_role_and_relogin(app):
    login(app)
    me = app.get("/api/auth").json()["device"]["id"]
    assert app.patch(f"/api/devices/{me}", json={"role": "monitor"}).status_code == 400
    assert app.patch(f"/api/devices/{me}", json={"name": "HP Ibu 2"}).status_code == 200
    login(app, name="HP Ibu 3")                                                    # HP yang sama tidak tercatat dua kali
    assert [p["name"] for p in app.get("/api/devices").json()["phones"]] == ["HP Ibu 3"]
    app.post("/api/logout")
    assert app.ctx.devices.view(None) == []


@pytest.mark.parametrize("ua,name", [
    ("Mozilla/5.0 (Linux; Android 13; SM-A125F Build/TP1A; wv) AppleWebKit GUIDEO-APK/1.0.3", "SM-A125F"),
    ("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit Chrome/120", "HP Android"), ("", "Perangkat"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Komputer Windows")])
def test_guess_name(ua, name):
    assert guess_name(ua) == name


def test_cookie_survives_clock_going_back(tmp_path, monkeypatch):
    """Vest mati listrik: jamnya mundur sampai NTP, HP yang baru masuk tidak boleh diminta login lagi."""
    import time

    from guardian.api.auth import MAX_AGE, Auth

    class D:
        def get(self, id_):
            return {"id": id_} if id_ else None
    a = Auth("x", "rahasia", tmp_path, D())
    token, now = a.make_token("hp"), time.time()
    monkeypatch.setattr("guardian.api.auth.time.time", lambda: now - 44 * 3600)
    assert a.device(token) == {"id": "hp"}
    monkeypatch.setattr("guardian.api.auth.time.time", lambda: now + MAX_AGE + 60)
    assert a.device(token) is None
