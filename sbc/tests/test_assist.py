"""HP membantu YOLO: perpindahan vest <-> HP, pengawasan vest, dan kontrak /ws/assist."""
import json
import threading
import time

import bcrypt
import cv2
import numpy as np
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from guardian.api.main import create_app
from guardian.bus import Bus
from guardian.config import Config
from guardian.context import AppContext
from guardian.state import State
from guardian.storage.db import Database
from guardian.vision import pipeline as pl
from guardian.child import ChildLink
from guardian.devices import CHILD
from guardian.vision.assist import ACTIVE, OFF, TRIAL, PhoneAssist
from guardian.vision.preprocess import PreprocessConfig, Preprocessor

JPEG = cv2.imencode(".jpg", np.zeros((240, 320, 3), np.uint8))[1].tobytes()
KNIFE = [1, 0.9, 10, 20, 110, 120]


def make(tmp_path, clock=time.monotonic, **vision):
    (tmp_path / "m.onnx").write_bytes(b"model")
    cfg = Config({"vision": {"enabled": True, "model": str(tmp_path / "m.onnx"), "names": ["gunting", "pisau"],
                             "classes": ["gunting", "pisau"], "conf": 0.45, "max_fps": 20,
                             "thermal": {"enabled": False}, **vision}, "storage": {"db": str(tmp_path / "g.db")}}, tmp_path)
    state, pre = State(), Preprocessor()
    return cfg, state, pre, PhoneAssist(cfg, state, pre, clock)


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def answer(a, clock, dets=(), after=0.1, conn="ibu"):
    seq, _ = a.next_frame(conn, JPEG)
    clock.t += after
    a.result({"seq": seq, "w": 320, "h": 240, "ms": 20, "dets": list(dets)})


def test_trial_then_active_then_back(tmp_path):
    clock = Clock()
    _, state, _, a = make(tmp_path, clock)
    assert a.next_frame("ibu", JPEG) is None                # belum ada HP
    a.attach("ibu", "1", "HP Ibu")
    for _ in range(4):
        answer(a, clock)
    answer(a, clock, after=1.2)                             # terlambat: hitungan diulang dari nol
    for _ in range(4):
        answer(a, clock, [KNIFE])
    assert a.mode == TRIAL and not a.active() and a.results.empty()         # masa uji: hasil HP belum dipakai
    answer(a, clock, [KNIFE])
    assert a.active() and state.value("vision", "assist") == {"mode": ACTIVE, "name": "HP Ibu", "reason": ""}
    assert a.results.get()[1]["dets"][0]["label"] == "pisau"
    a.next_frame("ibu", JPEG)                               # HP menghilang tanpa pamit
    clock.t += 2.9
    assert a.active()
    clock.t += 0.2
    assert not a.active() and a.mode == OFF
    assert a.next_frame("ibu", JPEG) and a.mode == TRIAL    # diuji ulang dari awal
    a.detach("ibu", "baterai HP rendah")
    assert state.value("vision", "assist") == {"mode": OFF, "name": None, "reason": "baterai HP rendah"}
    assert a.state_of("1") == OFF and a.notes["1"] == "baterai HP rendah"


def test_which_phone_is_used(tmp_path):
    """Otomatis: HP anak dulu, lalu yang lebih dulu tersambung. Pilihan pengelola mengalahkan semuanya selama HP itu ada."""
    clock = Clock()
    _, state, _, a = make(tmp_path, clock)

    def used():
        for c in ("ibu", "ayah", "anak"):
            a.next_frame(c, JPEG)
        return a.current
    a.attach("ibu", "1", "HP Ibu")
    a.attach("ayah", "2", "HP Ayah")
    assert used() == "ibu" and a.state_of("1") == TRIAL and a.state_of("2") == "ready"
    for _ in range(5):
        clock.t += 1
        a._pending.clear()
        answer(a, clock)
    assert a.active()
    a.attach("anak", CHILD, "HP Anak")
    assert used() == "anak" and a.mode == TRIAL             # vest penuh lagi sampai HP baru lulus uji
    assert state.value("vision", "assist")["name"] == "HP Anak"
    a.prefer = "2"
    assert used() == "ayah"
    a.detach("ayah")
    assert used() == "anak"                                 # HP pilihan tidak ada: kembali otomatis
    a.detach("anak", "baterai HP di bawah 50%")
    assert used() == "ibu"
    a.attach("ibu baru", "1", "HP Ibu")                     # menyambung lagi sebelum sambungan lama diketahui putus
    assert a.next_frame("ibu", JPEG) is None and a.next_frame("ibu baru", JPEG)
    a.detach("ibu")                                         # sambungan lama akhirnya ditutup: tidak berpengaruh
    assert a.current == "ibu baru" and a.mode == TRIAL


def test_failing_phone_is_replaced(tmp_path):
    clock = Clock()
    _, state, _, a = make(tmp_path, clock)
    a.attach("anak", CHILD, "HP Anak")
    a.attach("ibu", "1", "HP Ibu")
    for _ in range(14):
        answer(a, clock, after=1.5, conn="anak")
    assert a.next_frame("anak", JPEG) is None and a.notes[CHILD] == "HP terlalu lambat"
    assert a.next_frame("ibu", JPEG) and state.value("vision", "assist")["name"] == "HP Ibu"
    assert a.state_of(CHILD) == OFF
    a.unblock(CHILD)                                        # kinerjanya diganti di menu Perangkat: dicoba lagi sekarang
    assert a.next_frame("anak", JPEG) and a.mode == TRIAL


def test_vest_overrules_phone_that_misses_a_knife(tmp_path):
    clock = Clock()
    _, state, _, a = make(tmp_path, clock)
    a.attach("ibu", "1", "HP")
    for _ in range(5):
        answer(a, clock, [KNIFE])
    assert a.agrees([{"label": "pisau"}]) and a.agrees([])
    clock.t += 1.6                                          # laporan HP terakhir sudah lama, vest masih melihat pisau
    assert not a.agrees([{"label": "pisau"}])
    assert not a.active() and "tidak melihat" in state.value("vision", "assist")["reason"]
    clock.t += 59
    assert a.next_frame("ibu", JPEG) is None
    clock.t += 2
    assert a.next_frame("ibu", JPEG) and a.mode == TRIAL


def test_slow_phone_is_left_alone(tmp_path):
    clock = Clock()
    _, state, _, a = make(tmp_path, clock)
    a.attach("ibu", "1", "HP lama")
    for _ in range(14):
        answer(a, clock, after=1.5)
    assert a.next_frame("ibu", JPEG) is None and state.value("vision", "assist")["reason"] == "HP terlalu lambat"
    clock.t += 599
    assert a.next_frame("ibu", JPEG) is None
    clock.t += 2
    assert a.next_frame("ibu", JPEG) and a.mode == TRIAL


def test_image_processing_preset_stays_on_vest(tmp_path):
    clock = Clock()
    _, _, pre, a = make(tmp_path, clock)
    a.attach("ibu", "1", "HP")
    for _ in range(5):
        answer(a, clock)
    assert a.active()
    pre.set_config(PreprocessConfig(clahe_clip=4.0))        # tanpa clahe, clip tidak berpengaruh
    assert a.active()
    pre.set_config(PreprocessConfig(gamma=1.4))
    assert not a.active() and a.next_frame("ibu", JPEG) is None


@pytest.mark.parametrize("bad", [
    {"dets": [[5, 0.9, 0, 0, 1, 1]]}, {"dets": [[0, 1.5, 0, 0, 1, 1]]}, {"dets": [[0, 0.9, 0, 0, 1]]},
    {"dets": [[0, 0.9, 0, 0, float("nan"), 1]]}, {"dets": [KNIFE] * 51}, {"w": 0}, {"dets": "x"}])
def test_bad_answers_are_refused(tmp_path, bad):
    a = make(tmp_path)[3]
    a.attach("ibu", "1", "HP")
    seq, _ = a.next_frame("ibu", JPEG)
    with pytest.raises((ValueError, TypeError)):
        a.result({"seq": seq, "w": 320, "h": 240, "ms": 1, "dets": [], **bad})


class Reader:
    """Kamera 50 fps."""

    def __init__(self):
        self.t0 = time.monotonic()

    def latest(self):
        return JPEG, time.time(), int((time.monotonic() - self.t0) * 50)

    def wait_new(self, last, timeout=1.0):
        time.sleep(0.02)
        return self.latest()


class Vest:
    """Pengganti proses vision: mencatat frame yang di-YOLO vest."""

    def __init__(self):
        self.own, self.given, self.see = [], 0, []

    def process(self, jpeg, pre, opts):
        if "given" in opts:
            self.given += 1
            dets = opts["given"]
        else:
            self.own.append(time.monotonic())
            dets = self.see
        return {"w": 320, "h": 240, "lat": {"total": 1.0}, "dets": dets, "candidate": bool(dets), "jpeg": b"x" if dets else None}


def until(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "waktu habis"
        time.sleep(0.01)


def test_pipeline_slows_down_while_phone_helps_and_recovers(tmp_path):
    cfg, state, pre, a = make(tmp_path, assist={"timeout_s": 0.6, "vest_fps": 0.5, "trial": 3})
    vest, hits, stop = Vest(), [], threading.Event()
    p = pl.VisionPipeline(cfg, state, Reader(), pre, vest, lambda best, jpeg: hits.append(best), assist=a)
    dets, hp_on = [], threading.Event()
    hp_on.set()

    def phone():
        while not stop.is_set():
            f = a.next_frame("ibu", JPEG) if hp_on.is_set() else None
            if f:
                a.result({"seq": f[0], "w": 320, "h": 240, "ms": 5, "dets": list(dets)})
            time.sleep(0.03)
    p.start()
    try:
        until(lambda: len(vest.own) > 5)
        a.attach("ibu", "1", "HP")
        threading.Thread(target=phone, daemon=True).start()
        until(a.active)
        time.sleep(0.1)
        n = len(vest.own)
        time.sleep(0.8)
        assert len(vest.own) - n <= 1                       # ±20 fps menjadi 0,5 fps
        assert vest.given == 0                              # tanpa benda dan tanpa penonton: proses vision tidak dibangunkan
        dets.append(KNIFE)
        until(lambda: hits)                                 # alarm dari hasil HP, lewat filter temporal yang sama
        assert hits[0]["label"] == "pisau" and state.get("vision")["detections"][0]["label"] == "pisau"
        assert p.candidate_at > 0
        dets.clear()
        until(lambda: state.get("vision")["detections"] == [])
        hp_on.clear()                                       # HP diam: vest penuh lagi dalam timeout_s + 0,2 s
        t = time.monotonic()
        until(lambda: a.mode == OFF, 2)
        until(lambda: sum(x > t for x in list(vest.own)) > 4, 2)
        assert time.monotonic() - t < 1.5
    finally:
        stop.set()
        p.stop()
        p.join(3)


@pytest.fixture
def web(tmp_path):
    """Vest dengan HP pengelola (c), HP pemantau (c.monitor), dan HP anak (c.child = header token)."""
    cfg, state, pre, a = make(tmp_path)
    (tmp_path / "web").mkdir()
    cfg.env.update(WEB_PASSWORD_HASH=bcrypt.hashpw(b"rahasia", bcrypt.gensalt(4)).decode(), SESSION_SECRET="uji")
    db = Database(tmp_path / "g.db", cfg.tz)
    ctx = AppContext(cfg=cfg, state=state, bus=Bus(), db=db, snapshots=None, reader=Reader(), preprocessor=pre, assist=a)
    ctx.child = ChildLink(cfg, state, db)
    app = create_app(ctx)
    apk = {"user-agent": "Mozilla/5.0 (Linux; Android 13; SM-A125F) GUIDEO-APK/1.0.4"}

    def phone(ip="192.168.60.20", cookies=None):
        t = TestClient(app, client=(ip, 1), headers=apk, cookies=cookies)       # IP lokal = lewat hotspot
        t.portal = c.portal
        return t
    with TestClient(app, client=("192.168.60.20", 1), headers=apk) as c:
        c.portal.call(db.init)
        c.ctx, c.a, c.phone = ctx, a, phone
        yield c
        c.portal.call(db.close)


def login(c):
    c.post("/api/login", json={"password": "rahasia", "name": "HP Ibu"})
    c.monitor = c.phone()
    c.monitor.post("/api/login", json={"password": c.post("/api/devices/invite", json={"role": "monitor"}).json()["code"], "name": "HP Guru"})
    c.child = {"authorization": "Bearer " + c.post("/api/child/pair", json={"password": "rahasia", "name": "HP Anak"}).json()["token"]}


def closed(ws):
    with pytest.raises(WebSocketDisconnect) as e:
        while True:
            ws.receive_bytes()
    return e.value.code


def ready(ws):
    hello = ws.receive_json()
    ws.send_json({"ready": hello["model"]})
    return hello


def test_ws_assist_contract(web):
    def refused(client, **kw):
        with pytest.raises(WebSocketDisconnect) as e, client.websocket_connect("/ws/assist", **kw) as ws:
            ws.receive_json()
        return e.value.code
    c, a = web, web.a
    assert refused(c) == 4401 and c.get("/api/model").status_code == 401
    assert refused(c, headers={"authorization": "Bearer salah"}) == 4401
    login(c)
    for r in (c.get("/api/model"), c.phone().get("/api/model", headers=c.child)):
        assert r.content == b"model" and r.headers["x-model-hash"] == a.model["hash"]
    assert refused(c.phone("8.8.8.8", c.cookies)) == 4503           # lewat internet
    with c.websocket_connect("/ws/assist") as ws:
        assert ready(ws) == {"type": "hello", "model": a.model["hash"], "size": 5, "conf": 0.45, "iou": 0.45,
                             "phone": {"on": True, "threads": 2, "when": "open", "battery": 20, "heat": 43}}
        f = ws.receive_bytes()
        assert f[4:] == JPEG and a.mode == TRIAL and c.ctx.state.value("vision", "assist")["name"] == "HP Ibu"
        ws.send_text(json.dumps({"seq": int.from_bytes(f[:4], "little"), "w": 320, "h": 240, "ms": 9, "dets": [KNIFE]}))
        assert int.from_bytes(ws.receive_bytes()[:4], "little") == 2
        me = next(x for x in c.get("/api/devices").json()["phones"] if x["me"])
        assert me["online"]
        ws.send_json({"bye": "HP panas"})
        assert closed(ws) == 1000
    until(lambda: a.mode == OFF)
    assert c.ctx.state.value("vision", "assist")["reason"] == "HP panas"
    with c.websocket_connect("/ws/assist") as ws:                   # dicabut saat sedang membantu: langsung putus
        ready(ws)
        ws.receive_bytes()
        c.portal.call(c.app.state.auth.devices.remove, me["id"])
        closed(ws)
    until(lambda: a.mode == OFF)


def test_every_role_helps_and_child_goes_first(web):
    c, a = web, web.a
    login(c)
    with c.monitor.websocket_connect("/ws/assist") as guru:
        ready(guru)
        guru.receive_bytes()                                        # pemantau boleh membantu
        with c.phone().websocket_connect("/ws/assist", headers=c.child) as anak:
            assert ready(anak)["phone"] == {"on": True, "threads": 2, "when": "always", "battery": 50, "heat": 43}
            anak.receive_bytes()
            v = c.get("/api/assist").json()
            assert v["problem"] is None and v["prefer"] is None
            assert [(p["name"], p["child"], p["state"]) for p in v["phones"]] == [
                ("HP Anak", True, "trial"), ("HP Ibu", False, "off"), ("HP Guru", False, "ready")]
            guru_id = v["phones"][2]["id"]
            assert c.put("/api/assist", json={"prefer": guru_id}).status_code == 200
            until(lambda: a.state_of(guru_id) == TRIAL)
            assert c.put("/api/assist", json={"prefer": None}).status_code == 200
            until(lambda: a.state_of(CHILD) == TRIAL)
            assert c.put("/api/assist", json={"prefer": "tidak ada"}).status_code == 404
            c.portal.call(c.ctx.child.unpair)                       # HP anak dilepas: langsung putus, HP lain menggantikan
            assert closed(anak) == 4401
        until(lambda: a.state_of(guru_id) == TRIAL)


def test_settings_per_phone(web):
    c, a = web, web.a
    login(c)
    ids = {p["name"]: p["id"] for p in c.get("/api/assist").json()["phones"]}
    ibu = f"/api/assist/{ids['HP Ibu']}"
    assert c.monitor.get("/api/assist").status_code == 200
    assert c.monitor.put(ibu, json={"on": False}).status_code == 403                            # pemantau hanya melihat
    for bad in ({"speed": "ngebut"}, {"battery": 5}, {"battery": 90}, {"heat": 60}, {"when": "x"}):
        assert c.put(ibu, json=bad).status_code == 422
    with c.websocket_connect("/ws/alarm") as alarm, c.websocket_connect("/ws/assist") as ws:
        alarm.receive_json()
        assert alarm.receive_json() == {"type": "yolo", "on": True, "threads": 2, "when": "open", "battery": 20, "heat": 43}
        ready(ws)
        ws.receive_bytes()
        assert c.put(f"/api/assist/{CHILD}", json={"battery": 30}).json()["battery"] == 30      # bukan untuk HP ini
        new = c.put(ibu, json={"speed": "cepat", "when": "always", "heat": 40}).json()
        assert new == {"on": True, "speed": "cepat", "when": "always", "battery": 20, "heat": 40}
        want = {"on": True, "threads": 4, "when": "always", "battery": 20, "heat": 40}
        assert alarm.receive_json() == {"type": "yolo", **want}
        assert ws.receive_json()["phone"] == want                                               # tanpa menyambung ulang
        c.put(ibu, json={"on": False})
        assert ws.receive_json()["phone"]["on"] is False
        until(lambda: a.state_of(ids["HP Ibu"]) == OFF)
    assert c.phone().get("/api/child/status", headers=c.child).json()["yolo"] == {
        "on": True, "threads": 2, "when": "always", "battery": 30, "heat": 43}

    async def reload():                                                                         # bertahan setelah vest dinyalakan ulang
        await c.app.state.auth.devices.load()
        await c.ctx.child.load()
    c.portal.call(reload)
    got = {p["name"]: p["settings"] for p in c.get("/api/assist").json()["phones"]}
    assert got["HP Ibu"] == {**new, "on": False} and got["HP Anak"]["battery"] == 30
