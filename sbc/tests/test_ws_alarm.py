"""/ws/alarm: jalur alarm untuk layanan latar belakang APK."""
import asyncio

import bcrypt
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from guardian.bus import Bus
from guardian.config import Config
from guardian.context import AppContext
from guardian.state import State
from guardian.storage.db import Database


def ev(id_, ts, severity=2, type_="weapon"):
    return {"id": id_, "ts": f"2027-01-01T{ts}+07:00", "type": type_, "severity": severity, "data": {"label": "pisau"},
            "lat": None, "lon": None, "loc_src": "none", "snapshot": None, "notified": False, "acknowledged": False}


@pytest.fixture
def app(tmp_path):
    from guardian.api.main import create_app
    cfg = Config({"storage": {"db": str(tmp_path / "g.db")}}, tmp_path)
    cfg.env["WEB_PASSWORD_HASH"] = ""
    (tmp_path / "web").mkdir()
    ctx = AppContext(cfg=cfg, state=State(), bus=Bus(), db=Database(tmp_path / "g.db", cfg.tz), snapshots=None)
    with TestClient(create_app(ctx)) as c:
        c.portal.call(ctx.db.init)
        yield c, ctx
        c.portal.call(ctx.db.close)


def test_missed_then_live_then_ack(app):
    c, ctx = app
    for e in (ev("a", "10:00:00"), ev("b", "10:05:00"), ev("c", "10:06:00"), ev("d", "10:07:00", severity=1),
              ev("e", "10:08:00", 3, type_="panic")):
        c.portal.call(ctx.db.insert_event, e)
    c.portal.call(ctx.db.ack_event, "c")
    with c.websocket_connect("/ws/alarm?after=1") as ws:
        assert ws.receive_json() == {"type": "hello", "seq": 5}
        got = [ws.receive_json(), ws.receive_json()]
        assert [(m["id"], m["type"], m["missed"]) for m in got] == [("b", "alarm", True), ("e", "alarm", True)]
        assert [m["seq"] for m in got] == [2, 5] and "PANIC" in got[1]["title"] and got[1]["severity"] == 3 and "Lokasi" in got[1]["body"]

        async def publish(topic, msg):
            ctx.bus.publish(topic, msg)
        c.portal.call(publish, "event", ev("x", "10:09:00", severity=1))      # bukan alarm
        c.portal.call(publish, "event", ev("b", "10:05:00"))                  # sudah dikirim
        c.portal.call(publish, "event", ev("f", "10:10:00"))
        m = ws.receive_json()
        assert (m["id"], m["missed"], m["event"]) == ("f", False, "weapon")
        c.portal.call(publish, "event_update", {"id": "f", "notified": True})
        c.portal.call(publish, "event_update", {"id": "f", "acknowledged": True})
        assert ws.receive_json() == {"type": "ack", "id": "f"}

    async def queues():
        for _ in range(50):
            if not ctx.bus._tagged["event"]:
                return 0
            await asyncio.sleep(0.02)
        return len(ctx.bus._tagged["event"])
    assert c.portal.call(queues) == 0                                         # antrean dilepas saat HP pergi


def test_missed_alarm_survives_clock_going_back(app):
    """Orange Pi tanpa RTC: setelah mati listrik jamnya bisa mundur puluhan jam sampai NTP."""
    c, ctx = app
    c.portal.call(ctx.db.insert_event, ev("a", "10:00:00"))
    c.portal.call(ctx.db.insert_event, {**ev("b", "10:00:00"), "ts": "2026-12-30T14:00:00+07:00"})
    with c.websocket_connect("/ws/alarm?after=1") as ws:
        ws.receive_json()
        assert ws.receive_json()["id"] == "b"
    with c.websocket_connect("/ws/alarm?after=900") as ws:                    # database vest dibuat baru
        ws.receive_json()
        assert [ws.receive_json()["id"], ws.receive_json()["id"]] == ["a", "b"]
    assert [e["id"] for e in c.get("/api/events").json()] == ["b", "a"]


def test_no_history_without_after_and_login_required(app):
    c, ctx = app
    c.portal.call(ctx.db.insert_event, ev("a", "10:00:00"))
    with c.websocket_connect("/ws/alarm") as ws:
        assert ws.receive_json()["type"] == "hello"
        c.portal.call(ctx.bus.publish, "event", ev("z", "11:00:00"))
        assert ws.receive_json()["id"] == "z"
    auth = c.app.state.auth
    auth.password_hash, auth.enabled = bcrypt.hashpw(b"x", bcrypt.gensalt(4)).decode(), True
    with pytest.raises(WebSocketDisconnect) as e:
        with c.websocket_connect("/ws/alarm"):
            pass
    assert e.value.code == 4401
