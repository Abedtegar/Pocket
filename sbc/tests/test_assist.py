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


def answer(a, clock, dets=(), after=0.1):
    seq, _ = a.next_frame(JPEG)
    clock.t += after
    a.result({"seq": seq, "w": 320, "h": 240, "ms": 20, "dets": list(dets)})


def test_trial_then_active_then_back(tmp_path):
    clock = Clock()
    _, state, _, a = make(tmp_path, clock)
    assert a.next_frame(JPEG) is None                       # belum ada HP
    assert a.attach("HP Ibu") and not a.attach("HP Ayah")   # satu HP saja
    for _ in range(4):
        answer(a, clock)
    answer(a, clock, after=1.2)                             # terlambat: hitungan diulang dari nol
    for _ in range(4):
        answer(a, clock, [KNIFE])
    assert a.mode == TRIAL and not a.active() and a.results.empty()         # masa uji: hasil HP belum dipakai
    answer(a, clock, [KNIFE])
    assert a.active() and state.value("vision", "assist") == {"mode": ACTIVE, "name": "HP Ibu", "reason": ""}
    assert a.results.get()[1]["dets"][0]["label"] == "pisau"
    a.next_frame(JPEG)                                      # HP menghilang tanpa pamit
    clock.t += 2.9
    assert a.active()
    clock.t += 0.2
    assert not a.active() and a.mode == OFF
    assert a.next_frame(JPEG) and a.mode == TRIAL           # diuji ulang dari awal
    a.detach("baterai HP rendah")
    assert state.value("vision", "assist") == {"mode": OFF, "name": None, "reason": "baterai HP rendah"}
    assert a.attach("HP Ayah")


def test_vest_overrules_phone_that_misses_a_knife(tmp_path):
    clock = Clock()
    _, state, _, a = make(tmp_path, clock)
    a.attach("HP")
    for _ in range(5):
        answer(a, clock, [KNIFE])
    assert a.agrees([{"label": "pisau"}]) and a.agrees([])
    clock.t += 1.6                                          # laporan HP terakhir sudah lama, vest masih melihat pisau
    assert not a.agrees([{"label": "pisau"}])
    assert not a.active() and "tidak melihat" in state.value("vision", "assist")["reason"]
    clock.t += 59
    assert a.next_frame(JPEG) is None
    clock.t += 2
    assert a.next_frame(JPEG) and a.mode == TRIAL


def test_slow_phone_is_left_alone(tmp_path):
    clock = Clock()
    _, state, _, a = make(tmp_path, clock)
    a.attach("HP lama")
    for _ in range(14):
        answer(a, clock, after=1.5)
    assert a.next_frame(JPEG) is None and state.value("vision", "assist")["reason"] == "HP terlalu lambat"
    clock.t += 599
    assert a.next_frame(JPEG) is None
    clock.t += 2
    assert a.next_frame(JPEG) and a.mode == TRIAL


def test_image_processing_preset_stays_on_vest(tmp_path):
    clock = Clock()
    _, _, pre, a = make(tmp_path, clock)
    a.attach("HP")
    for _ in range(5):
        answer(a, clock)
    assert a.active()
    pre.set_config(PreprocessConfig(clahe_clip=4.0))        # tanpa clahe, clip tidak berpengaruh
    assert a.active()
    pre.set_config(PreprocessConfig(gamma=1.4))
    assert not a.active() and a.next_frame(JPEG) is None


@pytest.mark.parametrize("bad", [
    {"dets": [[5, 0.9, 0, 0, 1, 1]]}, {"dets": [[0, 1.5, 0, 0, 1, 1]]}, {"dets": [[0, 0.9, 0, 0, 1]]},
    {"dets": [[0, 0.9, 0, 0, float("nan"), 1]]}, {"dets": [KNIFE] * 51}, {"w": 0}, {"dets": "x"}])
def test_bad_answers_are_refused(tmp_path, bad):
    a = make(tmp_path)[3]
    a.attach("HP")
    seq, _ = a.next_frame(JPEG)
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
            f = a.next_frame(JPEG) if hp_on.is_set() else None
            if f:
                a.result({"seq": f[0], "w": 320, "h": 240, "ms": 5, "dets": list(dets)})
            time.sleep(0.03)
    p.start()
    try:
        until(lambda: len(vest.own) > 5)
        a.attach("HP")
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


def test_ws_assist_contract(tmp_path):
    cfg, state, pre, a = make(tmp_path)
    (tmp_path / "web").mkdir()
    cfg.env.update(WEB_PASSWORD_HASH=bcrypt.hashpw(b"rahasia", bcrypt.gensalt(4)).decode(), SESSION_SECRET="uji")
    db = Database(tmp_path / "g.db", cfg.tz)
    ctx = AppContext(cfg=cfg, state=state, bus=Bus(), db=db, snapshots=None, reader=Reader(), preprocessor=pre, assist=a)
    app = create_app(ctx)

    def code(client, **kw):
        with pytest.raises(WebSocketDisconnect) as e, client.websocket_connect("/ws/assist", **kw) as ws:
            ws.receive_json()
        return e.value.code
    with TestClient(app, client=("192.168.60.20", 1)) as c:
        c.portal.call(db.init)
        assert code(c) == 4401 and c.get("/api/model").status_code == 401
        c.post("/api/login", json={"password": "rahasia", "name": "HP Ibu"})
        r = c.get("/api/model")
        assert r.content == b"model" and r.headers["x-model-hash"] == a.model["hash"]
        far = TestClient(app, client=("8.8.8.8", 1), cookies=c.cookies)         # lewat internet (uvicorn mengisi alamat asli)
        far.portal = c.portal
        assert code(far) == 4503
        with c.websocket_connect("/ws/assist") as ws:
            hello = ws.receive_json()
            assert hello == {"type": "hello", "model": a.model["hash"], "size": 5, "conf": 0.45, "iou": 0.45}
            ws.send_json({"ready": hello["model"]})
            f = ws.receive_bytes()
            assert f[4:] == JPEG and a.mode == TRIAL and state.value("vision", "assist")["name"] == "HP Ibu"
            with c.websocket_connect("/ws/assist") as two:
                two.receive_json()
                two.send_json({"ready": hello["model"]})
                with pytest.raises(WebSocketDisconnect) as e:
                    two.receive_json()
                assert e.value.code == 4409 and a.mode == TRIAL                # HP kedua tidak mengganggu yang pertama
            ws.send_text(json.dumps({"seq": int.from_bytes(f[:4], "little"), "w": 320, "h": 240, "ms": 9, "dets": [KNIFE]}))
            assert int.from_bytes(ws.receive_bytes()[:4], "little") == 2
            me = next(x for x in c.get("/api/devices").json()["phones"] if x["me"])
            assert me["online"]
            ws.send_json({"bye": "HP panas"})
            with pytest.raises(WebSocketDisconnect):
                while True:
                    ws.receive_bytes()
        until(lambda: a.mode == OFF)
        assert state.value("vision", "assist")["reason"] == "HP panas"
        with c.websocket_connect("/ws/assist") as ws:                          # dicabut saat sedang membantu: langsung putus
            ws.send_json({"ready": ws.receive_json()["model"]})
            ws.receive_bytes()
            c.portal.call(app.state.auth.devices.remove, me["id"])
            with pytest.raises(WebSocketDisconnect):
                while True:
                    ws.receive_bytes()
        until(lambda: a.mode == OFF)
        c.portal.call(db.close)
