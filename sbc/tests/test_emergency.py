"""Panggilan darurat: toggle, siapa yang berbicara, suara dua arah, rekaman tak terjawab, dan lanjut setelah vest restart."""
import asyncio
import threading
import time

import bcrypt
import pytest
from starlette.testclient import TestClient

from guardian import emergency as em_mod
from guardian.audio.mic import RATE, MicHub
from guardian.bus import Bus
from guardian.child import ChildLink
from guardian.config import Config
from guardian.context import AppContext
from guardian.devices import Devices
from guardian.emergency import Emergency, _put, ulaw, unlaw
from guardian.engine.event_engine import EventEngine
from guardian.state import State
from guardian.storage.db import Database
from guardian.storage.snapshots import AudioStore


class Talk:
    def __init__(self):
        self.got, self.active = b"", False

    async def start(self, rate):
        self.active = True

    async def feed(self, data):
        self.got += data
        return True

    async def stop(self):
        self.active = False


@pytest.fixture
def app(tmp_path, monkeypatch):
    from guardian.api.main import create_app

    async def fake_opus(data, fmt="s16le"):
        assert fmt == "mulaw"
        return b"OggS" + bytes(data)
    monkeypatch.setattr(em_mod, "encode_opus", fake_opus)
    cfg = Config({"storage": {"db": str(tmp_path / "g.db")}, "mic": {"clip_before_s": 1, "clip_after_s": 0.4},
                  "emergency": {"reanswer_s": 0.6}}, tmp_path)
    cfg.env.update(WEB_PASSWORD_HASH=bcrypt.hashpw(b"rahasia", bcrypt.gensalt(4)).decode(), SESSION_SECRET="uji")
    (tmp_path / "web").mkdir()
    state, bus, db = State(), Bus(), Database(tmp_path / "g.db", cfg.tz)
    ctx = AppContext(cfg=cfg, state=state, bus=bus, db=db, snapshots=None)
    ctx.devices, ctx.child, ctx.talk = Devices(db), ChildLink(cfg, state, db), Talk()
    ctx.mic = MicHub(cfg, state, lambda c: True, lambda: ctx.talk.active)
    ctx.audio = AudioStore(tmp_path / "audio")
    ctx.engine = EventEngine(cfg, state, bus, db, None, None, None, lambda: None)

    def fresh():
        ctx.emergency = ctx.engine.emergency = Emergency(cfg, db, bus, ctx.mic, ctx.talk, ctx.audio)
        bus._handlers.clear()
        bus.on("event", ctx.emergency.on_event)
        bus.on("event_update", ctx.emergency.on_update)
    fresh()
    a = create_app(ctx)
    with TestClient(a) as c:
        c.portal.call(db.init)
        c.portal.call(lambda: _bind(bus))
        c.ctx, c.app_, c.fresh, c.first = ctx, a, fresh, [0]
        assert c.post("/api/login", json={"password": "rahasia", "name": "HP Ibu"}).status_code == 200
        c.token = c.post("/api/child/pair", json={"password": "rahasia", "phone": "0812-345"}).json()["token"]
        yield c
        c.portal.call(db.close)


async def _bind(bus):
    bus.bind(asyncio.get_running_loop())


def hdr(c):
    return {"Authorization": f"Bearer {c.token}"}


def speak(c, value, n=RATE // 10):
    """Suara di mikrofon vest (thread USB)."""
    pcm = int(value).to_bytes(2, "little", signed=True) * n
    c.ctx.mic.push(c.first[0], pcm)
    c.first[0] += n


def other(c, name):
    code = c.post("/api/devices/invite", json={}).json()["code"]
    o = TestClient(c.app_)
    o.portal = c.portal
    assert o.post("/api/login", json={"password": code, "name": name}).status_code == 200
    return o


def until(ws, f, what="pesan"):
    for _ in range(80):
        m = ws.receive()
        v = m.get("bytes") if m.get("bytes") is not None else __import__("json").loads(m["text"])
        if f(v):
            return v
    raise AssertionError(f"{what} tidak datang")


def is_state(**kw):
    return lambda v: isinstance(v, dict) and all(v.get(k) == x for k, x in kw.items())


def wait(f, s=5):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if v := f():
            return v
        time.sleep(0.02)
    raise AssertionError("tidak terjadi")


def panic(c, **kw):
    return c.post("/api/child/panic", json=kw, headers=hdr(c)).json()


def test_ulaw_roundtrip_and_queue_keeps_state():
    import array
    x = array.array("h", [0, 100, -100, 5000, -5000, 32000, -32000])
    y = array.array("h", unlaw(ulaw(x.tobytes())))
    assert all(abs(a - b) <= max(16, abs(a) // 16) for a, b in zip(x, y)) and ulaw(b"\0\0") == b"\xff"

    async def q():
        q = asyncio.Queue(maxsize=em_mod.QUEUE)
        _put(q, {"type": "state"})
        for i in range(200):
            _put(q, bytes([i]))
        got = [q.get_nowait() for _ in range(q.qsize())]
        assert {"type": "state"} in got and got[-1] == bytes([199])
    asyncio.run(q())


def test_phone_call_both_ways_with_second_listener(app):
    with app.websocket_connect("/ws/alarm") as alarm:
        until(alarm, is_state(type="hello"))
        assert until(alarm, is_state(type="call"))["phase"] == "idle"
        r = panic(app, lat=-7.2, lon=112.7)
        assert r["ok"] and panic(app)["id"] == r["id"]                              # tekanan ganda = kejadian yang sama
        assert until(alarm, is_state(type="call"))["phase"] == "ringing"
        assert until(alarm, is_state(type="alarm"))["id"] == r["id"]
        with app.websocket_connect(f"/ws/child/call?id={r['id']}", headers=hdr(app)) as kid:
            assert until(kid, is_state(type="state"))["send"] is True
            kid.send_bytes(b"\x10" * 320)
            guru = other(app, "HP Guru")
            with app.websocket_connect("/ws/call") as ibu, guru.websocket_connect("/ws/call") as gr:
                ibu.send_json({"do": "answer"})
                v = until(ibu, is_state(phase="answered"))
                assert v["answered_by"] == "HP Ibu" and v["audio"] == "phone" and v["me"] == "talker"
                until(alarm, is_state(type="call", phase="answered"))               # sirene di HP lain berhenti
                gr.send_json({"do": "answer"})
                assert until(gr, is_state(phase="answered", listeners=2))["me"] == "listener"
                kid.send_bytes(b"\x22" * 320)
                for ws in (ibu, gr):
                    until(ws, lambda v: v == b"\x22" * 320, "suara anak")
                gr.send_bytes(b"\x01" * 320)                                         # bukan giliran: dibuang
                ibu.send_bytes(b"\x33" * 320)
                assert until(kid, lambda v: isinstance(v, bytes)) == b"\x33" * 320
                assert app.post(f"/api/events/{r['id']}/ack").status_code == 200
                until(ibu, is_state(type="ended"))
                assert until(kid, is_state(ended=True))["on"] is False
        until(alarm, is_state(type="call", phase="ended"))
    assert app.ctx.emergency.call is None
    assert panic(app)["id"] != r["id"]                                               # permintaan baru, tanpa jeda
    ev = app.portal.call(app.ctx.db.get_event, r["id"])
    assert not ev["data"].get("unanswered") and ev["loc_src"] == "phone"


def test_unanswered_is_recorded_toggle_off_keeps_alarm_and_rings_again(app):
    with app.websocket_connect("/ws/alarm") as alarm:
        r = panic(app)
        with app.websocket_connect(f"/ws/child/call?id={r['id']}", headers=hdr(app)) as kid:
            until(kid, is_state(send=True))
            kid.send_bytes(b"\x44" * 16000)
            kid.send_bytes(b"\x55" * 4000)
            wait(lambda: len(app.ctx.emergency.call.rec) >= 20000)
            assert app.post("/api/child/panic/off", headers=hdr(app)).json() == {"ok": True}
            assert until(kid, is_state(on=False))["ended"] is False
        v = until(alarm, is_state(type="call", on=False))
        assert v["phase"] == "ringing"                                               # sirene tetap sampai ditandai aman
        rec = until(alarm, is_state(type="recording"))
        assert rec["id"] == r["id"] and app.get(rec["url"]).content.startswith(b"OggS\x44")
        # dinyalakan lagi = kejadian baru: alarm, notifikasi, dan lokasi yang baru
        r2 = panic(app, lat=-7.9, lon=112.1)
        assert r2["id"] != r["id"] and until(alarm, is_state(type="call", on=True, id=r2["id"]))["phase"] == "ringing"
        assert until(alarm, is_state(type="alarm"))["id"] == r2["id"]
        assert app.portal.call(app.ctx.db.get_event, r2["id"])["lat"] == -7.9
        r3 = app.post("/api/events/ack_all").json()                                    # panggilan yang berjalan tidak ikut ditutup
        assert r3 == {"acknowledged": 1, "call_kept": True} and app.ctx.emergency.call.id == r2["id"]
        assert until(alarm, is_state(type="ack"))["id"] == r["id"]                     # bukan "*": sirene tetap berbunyi
        assert app.ctx.state.get("alarm")["active"] is True
        app.post(f"/api/events/{r2['id']}/ack")
        until(alarm, is_state(type="call", phase="ended"))
        assert app.post("/api/events/ack_all").json() == {"acknowledged": 0, "call_kept": False}
        assert until(alarm, lambda v: isinstance(v, dict) and v.get("type") == "ack" and v["id"] == "*")
    with app.websocket_connect("/ws/alarm") as again:                                # HP yang mati saat kejadian
        assert until(again, is_state(type="recording"))["id"] == r["id"]


def test_button_uses_vest_mic_and_speaker(app):
    speak(app, 1000, RATE)                                                            # 1 detik sebelum tombol ditekan
    app.ctx.engine.trigger_panic_threadsafe()
    wait(lambda: app.ctx.emergency.on)
    call = app.ctx.emergency.call
    assert len(call.rec) == RATE
    with app.websocket_connect("/ws/call") as ibu:
        ibu.send_json({"do": "talk", "on": True})
        until(ibu, is_state(type="error"))                                            # belum menjawab
        ibu.send_json({"do": "answer"})
        assert until(ibu, is_state(me="talker"))["audio"] == "vest"
        speak(app, 1000)
        assert until(ibu, lambda v: isinstance(v, bytes)) == ulaw((1000).to_bytes(2, "little")) * (RATE // 10)
        ibu.send_json({"do": "talk", "on": True})
        until(ibu, is_state(type="speaking", on=True))
        ibu.send_bytes(ulaw((500).to_bytes(2, "little")) * 320)
        wait(lambda: len(app.ctx.talk.got) == 640)
        speak(app, 1000)
        assert set(until(ibu, lambda v: isinstance(v, bytes))) == {0xFF}              # speaker berbunyi: mikrofon hening
        ibu.send_json({"do": "talk", "on": False})
        until(ibu, is_state(type="speaking", on=False))
        assert not app.ctx.talk.active
        app.ctx.emergency.release_button_threadsafe()
        until(ibu, is_state(on=False))
        speak(app, 1000)
    app.portal.call(asyncio.sleep, 0.05)
    assert app.ctx.emergency.call and not app.ctx.emergency.on and not app.ctx.mic._listeners
    app.portal.call(asyncio.sleep, 0.8)
    assert app.ctx.emergency.view()["phase"] == "answered"                            # sudah dijawab dan dimatikan anak: tidak berdering lagi


def test_far_phone_does_not_use_vest_mic_and_resumes_after_restart(app):
    speak(app, 1000, RATE)
    app.ctx.child.report(code=None, local=False, lat=None, lon=None, acc_m=None, age_s=0, battery=None)
    r = panic(app)
    c = app.ctx.emergency.call
    assert c.near is False and not c.rec and app.ctx.emergency.view()["audio"] is None
    app.portal.call(_fresh, app)                                                     # vest mati lalu hidup lagi
    with app.websocket_connect(f"/ws/child/call?id={r['id']}", headers=hdr(app)) as kid:
        until(kid, is_state(send=True))
        assert app.ctx.emergency.call.id == r["id"] and app.ctx.emergency.view()["audio"] == "phone"
        app.delete("/api/child")
        kid.send_bytes(b"\x01")
        with pytest.raises(Exception):
            for _ in range(5):
                kid.receive_json()
    app.post(f"/api/events/{r['id']}/ack")
    with pytest.raises(Exception), app.websocket_connect("/ws/child/call", headers=hdr(app)) as kid:
        kid.receive_json()


async def _fresh(c):
    c.fresh()


def test_acked_event_cannot_be_resumed(app):
    r = panic(app)
    app.post(f"/api/events/{r['id']}/ack")
    with app.websocket_connect(f"/ws/child/call?id={r['id']}", headers=hdr(app)) as kid:
        assert kid.receive_json()["ended"] is True


def test_wrong_parent_phone_does_not_use_the_code(app):
    code = app.post("/api/devices/invite", json={"role": "child"}).json()["code"]
    bad = app.post("/api/child/pair", json={"password": code, "phone": "ibu"})
    assert bad.status_code == 400 and "nomor" in bad.json()["detail"]
    assert app.post("/api/child/pair", json={"password": code, "phone": "0812 999 000"}).json()["phone"] == "0812999000"


def test_parent_phone_reaches_child(app):
    assert app.get("/api/child/status", headers=hdr(app)).json()["phone"] == "0812345"
    assert app.get("/api/settings").json()["child"]["parent_phone"] == "0812-345"


def test_voice_alarm_opens_call_but_scream_does_not(app):
    speak(app, 1000)
    app.portal.call(app.ctx.engine.emit, "scream", {})
    assert app.ctx.emergency.call is None
    app.portal.call(app.ctx.engine.emit, "help_call", {})
    assert app.ctx.emergency.view()["origin"] == "vest"


def test_button_on_voice_call_is_a_new_panic(app):
    """Vest diam, jadi anak tidak tahu teriakannya sudah membuka panggilan. Tombolnya tidak boleh mematikan atau diam saja."""
    em = app.ctx.emergency
    app.portal.call(app.ctx.engine.emit, "help_call", {})
    first = em.call
    with app.websocket_connect("/ws/alarm") as alarm, app.websocket_connect("/ws/call") as ibu:
        ibu.send_json({"do": "answer"})
        until(ibu, is_state(phase="answered"))
        assert em.on and not em.button_on                                            # tahan = minta tolong, bukan mematikan
        em.release_button_threadsafe()
        app.ctx.engine.trigger_panic_threadsafe()
        a = until(alarm, is_state(type="alarm", event="panic"))
        v = until(ibu, is_state(type="state", id=a["id"]))                           # yang sedang mendengar tidak diputus
        assert v["phase"] == "answered" and v["me"] == "talker" and em.button_on and not first.on
        app.ctx.engine.trigger_panic_threadsafe()                                    # sudah menyala: bukan kejadian baru lagi
        app.portal.call(asyncio.sleep, 0.05)
        assert em.call.id == a["id"]
        em.release_button_threadsafe()
        until(ibu, is_state(on=False))
    app.portal.call(app.ctx.engine.emit, "distress", {})                             # sudah mati: teriakan berikutnya membuka lagi
    assert em.on and em.call.by == "voice"


def test_rings_and_records_again_when_answerer_leaves(app):
    with app.websocket_connect("/ws/alarm") as alarm:
        r = panic(app)
        with app.websocket_connect(f"/ws/child/call?id={r['id']}", headers=hdr(app)) as kid:
            kid.send_bytes(b"\x11" * 16000)
            with app.websocket_connect("/ws/call") as ibu:
                ibu.send_json({"do": "answer"})
                assert until(kid, is_state(answered_by="HP Ibu"))["send"]
                until(alarm, is_state(type="call", phase="answered", recording=False))
            v = until(kid, is_state(answered_by=None))                               # layar anak tidak lagi menulis "mendengarmu"
            assert v["send"] and app.ctx.emergency.view()["phase"] == "answered"
            kid.send_bytes(b"\x22" * 4000)                                           # langsung direkam lagi
            v = until(alarm, is_state(type="call", phase="ringing", ring=2))
            assert v["recording"] and b"\x22" * 4000 in bytes(app.ctx.emergency.call.rec)
            with app.websocket_connect("/ws/call") as ibu:                           # kembali sebelum 10 detik: tidak berdering
                ibu.send_json({"do": "answer"})
                until(kid, is_state(answered_by="HP Ibu"))
            with app.websocket_connect("/ws/call") as ibu:
                ibu.send_json({"do": "answer"})
                until(kid, is_state(answered_by="HP Ibu"))
                app.portal.call(asyncio.sleep, 0.8)
                assert app.ctx.emergency.view()["ring"] == 2


def test_silent_answerer_is_dropped(app, monkeypatch):
    from guardian.api import call
    monkeypatch.setattr(call, "GONE_S", 0.3)
    panic(app)
    with app.websocket_connect("/ws/call") as ibu:
        ibu.send_json({"do": "answer"})
        ibu.send_json({"do": "ping"})
        until(ibu, is_state(phase="answered"))
        wait(lambda: not app.ctx.emergency.call.listeners)


def test_timeout_is_not_reported_as_safe(app):
    app.ctx.cfg.set("emergency.max_s", 0.5)
    r = panic(app)
    with app.websocket_connect(f"/ws/child/call?id={r['id']}", headers=hdr(app)) as kid:
        assert until(kid, is_state(ended=True))["why"] == "timeout"
    assert not app.portal.call(app.ctx.db.get_event, r["id"])["acknowledged"]


def test_silent_phone_falls_back_to_vest_mic(app, monkeypatch):
    """Izin mikrofon HP anak dicabut: sambungannya ada, suaranya tidak."""
    monkeypatch.setattr(em_mod, "PHONE_SILENT_S", 0.3)
    monkeypatch.setattr(app.ctx.child, "report", lambda **k: True)
    speak(app, 1000)
    r = panic(app)
    with app.websocket_connect(f"/ws/child/call?id={r['id']}", headers=hdr(app)) as kid:
        assert app.ctx.emergency.view()["audio"] == "phone"
        end = time.monotonic() + 5
        while not app.ctx.mic._listeners and time.monotonic() < end:
            speak(app, 1000)
            time.sleep(0.05)
        n = len(app.ctx.emergency.call.rec)
        speak(app, 1000)
        wait(lambda: len(app.ctx.emergency.call.rec) > n)
        kid.send_bytes(b"\x22" * 320)                                                # suaranya datang: HP dipakai lagi
        wait(lambda: app.ctx.emergency.view()["audio"] == "phone")


def test_restart_reopens_unhandled_call(app):
    em = app.ctx.emergency
    app.ctx.engine.trigger_panic_threadsafe()
    wait(lambda: em.on)
    ev_id = em.call.id

    async def restart():
        app.fresh()
        await app.ctx.emergency.resume()
        return app.ctx.emergency.view()
    v = app.portal.call(restart)
    assert v["id"] == ev_id and v["phase"] == "ringing" and v["on"] and app.ctx.emergency.button_on
    app.ctx.emergency.release_button_threadsafe()
    wait(lambda: app.portal.call(app.ctx.db.get_event, ev_id)["data"].get("off"))
    v = app.portal.call(restart)
    assert v["phase"] == "ringing" and not v["on"]
    app.post(f"/api/events/{ev_id}/ack")
    assert app.portal.call(restart) is None


def test_button_hold_turns_off_but_first_press_never_does(monkeypatch):
    """Tekanan yang menyalakan panggilan tidak mematikannya walau ditahan lama."""
    from guardian import hw_gpio
    from guardian.sensors.panic_button import PanicButton
    log, state = [], {"on": False, "down": False}
    edge = threading.Event()

    class Fake:
        def __init__(self, *a, **k):
            pass

        def is_pressed(self):
            return state["down"]

        def level_high(self):
            return not state["down"]

        def wait_edge(self, t):
            hit = edge.wait(0.2)
            edge.clear()
            return hit

        def close(self):
            pass

    def press(s):
        state["down"] = True
        edge.set()
        time.sleep(s)
        state["down"] = False
        time.sleep(0.2)
    monkeypatch.setattr(hw_gpio, "InputButton", Fake)

    def on():
        log.append("nyala")
        state["on"] = True
    b = PanicButton("x", 0, 0, on, confirm_ms=20, is_on=lambda: state["on"], off_hold_ms=200,
                    on_hold=lambda: (log.append("mati"), state.update(on=False)))
    b.start()
    time.sleep(0.05)
    press(0.5)
    assert log == ["nyala"]
    press(0.1)                                                                        # terlalu singkat untuk mematikan
    assert log == ["nyala"]
    press(0.4)
    assert log == ["nyala", "mati"]
    press(0.1)
    b.stop()
    assert log == ["nyala", "mati", "nyala"]
