"""Perkelahian: saringan skor, gabungan tanda bahaya, pemantau kamera, klip, hak akses, dan kembali ke program lama."""
import asyncio
import importlib.util
import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import bcrypt
import cv2
import numpy as np
import pytest
from starlette.testclient import TestClient

from guardian.automation import blocks as B
from guardian.bus import Bus
from guardian.config import Config, load_config
from guardian.context import AppContext
from guardian.devices import Devices
from guardian.emergency import Emergency
from guardian.engine.event_engine import EventEngine
from guardian.fight.logic import FightFilter, FightFusion, SecondScore
from guardian.fight.monitor import FightMonitor, FrameRing, encode_mp4, turn_filter
from guardian.outputs.telegram import TITLES, format_message
from guardian.state import State
from guardian.storage.db import Database
from guardian.storage.snapshots import ClipStore

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sbc" / "tools"))
need_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg tidak ada")


def jpeg(level=128, w=320, h=240):
    return cv2.imencode(".jpg", np.full((h, w, 3), level, np.uint8))[1].tobytes()


# ---------------- logika murni ----------------
def test_one_score_per_second_ignores_warmup_and_gaps():
    s = SecondScore(gap_s=1)
    assert [s.add(t, p) for t, p in ((10.0, 0.2), (10.4, 0.4), (10.9, 0.6))] == [None] * 3
    start, score = s.add(11.1, 0.9)
    assert start == 10.0 and score == pytest.approx(0.4)
    assert s.add(13.5, 0.1) is None             # jeda: potongan detik sebelumnya tidak dinilai
    assert s.add(14.0, 0.1) == (13.5, pytest.approx(0.1))


def test_filter_needs_three_of_the_last_five_seconds():
    f = FightFilter()
    add = lambda sec, score: f.add(sec, score, 0.5, 3, 5)
    assert [add(s, x) for s, x in ((1, .9), (2, .1), (3, .9), (4, .1))] == [None] * 4
    assert add(5, .5) == 1                      # ambang ikut dihitung; awal = detik pertama yang tinggi
    assert add(6, .9) == 3                      # detik ke-1 sudah lewat jendela
    assert add(20, .9) is None and add(21, .9) is None      # jeda panjang: hitungan dari nol


def test_fight_alone_is_only_a_note():
    f = FightFusion(30)
    f.fight(100)
    assert [f.update(t) for t in (100, 115, 130, 131)] == [None] * 4
    f.sign("scream", 131)
    assert f.update(131) is None                # tanda datang terlambat


@pytest.mark.parametrize("sign", ["scream", "hr", "weapon"])
def test_second_sign_before_or_after_makes_one_alarm(sign):
    f = FightFusion(30)
    f.sign(sign, 71)
    f.fight(100)
    assert f.update(100) == sign and f.update(101) is None
    f = FightFusion(30)
    f.sign(sign, 69)
    f.fight(100)
    assert f.update(100) is None                # tanda lama: lebih dari 30 s
    f.sign(sign, 129)
    assert f.update(129) == sign and f.update(130) is None


def test_only_a_recent_emergency_holds_the_alarm():
    f = FightFusion(30)
    f.fight(100)
    f.sign("hr", 100)
    assert f.update(100, emergency_at=75) == "join" and f.update(110, emergency_at=75) is None
    f.fight(200)
    f.sign("hr", 200)
    assert f.update(200, emergency_at=169) == "hr"


def test_ring_keeps_ten_seconds_and_cuts_around_the_start():
    r = FrameRing(10)
    for t in range(100, 120):
        r.push(b"%d" % t, t)
    assert [t for t, _ in r.frames][0] == 109
    clip = r.cut(115, 5, 5)
    r.push(b"120", 120)
    r.push(b"121", 121)
    assert [t for t, _ in clip.frames] == list(range(110, 121))
    r.clear()
    assert r.latest() is None and len(clip.frames) == 11


# ---------------- pemantau ----------------
class Reader:
    def __init__(self):
        self.cbs = []

    def add_frame_callback(self, cb):
        self.cbs.append(cb)

    def remove_frame_callback(self, cb):
        if cb in self.cbs:
            self.cbs.remove(cb)

    def feed(self, data):
        for cb in list(self.cbs):
            cb(data, time.time())


class Worker:
    def __init__(self, prob=0.9):
        self.prob, self.seen, self.closed = prob, [], 0

    def process(self, data, t):
        self.seen.append(t)
        return {"prob": self.prob, "warm": True, "ms": 3.0}

    def close(self, kill=False):
        self.closed += 1


class Rig:
    """Rangkaian seperti __main__, tanpa model, kamera, dan mikrofon."""

    async def open(self, tmp_path, **fight):
        tmp_path.mkdir(exist_ok=True)
        (tmp_path / "m.onnx").write_bytes(b"x")
        self.cfg = Config({"heart_rate": {"high_bpm": 120}, "alerts": {"cooldown_s": {"fight": 60, "distress": 60, "panic": 10}},
                           "fight": {"model": "m.onnx", "fps": 5, "gap_s": 1, "threshold": 0.5, "need": 3, "window": 5, "window_s": 30,
                                     "clip_before_s": 1, "clip_after_s": 0.3, "hold_s": 30, "stop_c": 68, "resume_c": 64, **fight}}, tmp_path)
        self.state, self.bus, self.db = State(), Bus(), Database(tmp_path / "g.db", self.cfg.tz)
        self.bus.bind(asyncio.get_running_loop())
        await self.db.init()
        self.events, self.updates = [], []
        self.engine = EventEngine(self.cfg, self.state, self.bus, self.db, None, None, None, lambda: None)
        self.emergency = self.engine.emergency = Emergency(self.cfg, self.db, self.bus)
        self.bus.on("event", self.events.append)
        self.bus.on("event", self.emergency.on_event)
        self.bus.on("event_update", self.updates.append)
        self.bus.on("event_update", self.emergency.on_update)
        self.reader, self.worker, self.weapon, self.temp = Reader(), Worker(), 0.0, 50.0
        self.store = ClipStore(tmp_path / "clips")
        self.mon = FightMonitor(self.cfg, self.state, self.bus, self.db, self.reader, self.engine, self.emergency, self.store,
                                weapon_at=lambda: self.weapon, worker=self.worker, read_temp=lambda: self.temp)
        self.mon.set_mode("vest")
        return self

    def hr(self, bpm, age=0.0):
        self.state.update("hr", bpm=bpm, finger=True, ts=time.time() - age)

    async def settle(self):
        while self.mon._tasks:
            await asyncio.gather(*self.mon._tasks)

    async def fight(self):
        """Tiga detik berturut-turut dengan skor tinggi."""
        now = time.monotonic()
        for i in (3, 2, 1):
            self.mon.on_score(now - i, 0.9)
        await self.settle()
        self.mon.tick()
        await asyncio.sleep(0.05)

    def types(self):
        return [e["type"] for e in self.events]


def run(test, tmp_path, **fight):
    async def go():
        r = await Rig().open(tmp_path, **fight)
        try:
            await test(r)
        finally:
            await r.settle()
            r.mon.stop()
            await r.db.close()
    asyncio.run(go())


def test_fight_is_noted_then_high_heart_rate_makes_the_alarm(tmp_path):
    """Mikrofon tidak ada sama sekali di rangkaian ini."""
    async def t(r):
        await r.fight()
        assert r.types() == ["fight"] and r.events[0]["severity"] == 1 and not r.emergency.on
        r.hr(140, age=11)                       # detak lama tidak dihitung
        r.mon.tick()
        r.hr(119)
        r.mon.tick()
        r.hr(120)
        r.mon.tick()
        r.mon.tick()
        await asyncio.sleep(0.05)
        assert r.types() == ["fight", "distress"]
        assert r.events[1]["severity"] == 2 and (r.events[1]["data"]["cause"], r.events[1]["data"]["with"]) == ("fight", "hr")
        assert r.emergency.call.id == r.events[1]["id"]
        await r.fight()                         # masih berkelahi: satu catatan per menit
        assert r.types() == ["fight", "distress"]
    run(t, tmp_path)


def test_scream_and_blade_candidate_are_signs_too(tmp_path):
    async def scream(r):
        r.mon.on_sound("scream")                # teriakan lebih dulu, tanpa menunggu event-nya (bisa tertahan cooldown)
        await r.fight()
        assert r.types() == ["fight", "distress"] and r.events[1]["data"]["with"] == "scream"

    async def weapon(r):
        await r.fight()
        r.weapon = time.time()
        r.mon.tick()
        await asyncio.sleep(0.05)
        assert r.types() == ["fight", "distress"] and r.events[1]["data"]["with"] == "weapon"
    run(scream, tmp_path / "a")
    run(weapon, tmp_path / "b")


def test_pulse_and_weapon_alarms_do_not_hold_but_distress_cooldown_does_not_either(tmp_path):
    async def t(r):
        await r.engine.emit("hr_high", {})
        await r.engine.emit("weapon", {})
        r.engine._last["distress"] = time.monotonic() - 45          # cooldown 60 s masih berlaku, penahan 30 s sudah lewat
        r.hr(150)
        await r.fight()
        assert r.types() == ["hr_high", "weapon", "fight", "distress"]
    run(t, tmp_path)


def test_sound_alarm_still_being_saved_is_not_doubled(tmp_path):
    async def t(r):
        r.engine._last["distress"] = time.monotonic()               # emit() sudah mulai, event-nya belum tersebar
        r.hr(150)
        await r.fight()
        assert r.types() == ["fight"]
        r.bus.publish("event", {"id": "s1", "type": "distress", "ts": r.cfg.now_iso(), "data": {}})
        r.mon.tick()
        await asyncio.sleep(0.05)
        assert r.types() == ["fight", "distress"]                   # hanya yang dari suara
    run(t, tmp_path)


@need_ffmpeg
def test_clip_joins_a_call_that_is_already_on(tmp_path):
    async def t(r):
        ev = await r.engine.emit("panic", {"source": "button"}, force=True)
        r.mon.ring.push(jpeg(), time.monotonic() - 3.2)
        r.mon.ring.push(jpeg(), time.monotonic() - 2.9)
        r.hr(150)
        await r.fight()
        await r.settle()
        assert r.types() == ["panic", "fight"]
        assert (await r.db.get_event(ev["id"]))["video"] and (await r.db.get_event(r.events[1]["id"]))["video"] is None
    run(t, tmp_path)


def test_turning_off_forgets_everything(tmp_path):
    async def t(r):
        r.mon.ring.push(jpeg(), time.monotonic())
        await r.fight()
        r.mon.set_mode("mati")
        r.hr(150)
        r.mon.tick()
        r.mon.on_score(time.monotonic(), 0.9)
        await asyncio.sleep(0.05)
        assert r.types() == ["fight"] and r.mon.clip is None and r.mon.ring.latest() is None
        assert r.state.get("fight")["mode"] == "mati" and r.state.get("fight")["why"] is None
    run(t, tmp_path)


def test_long_fight_keeps_waiting_for_a_sign(tmp_path):
    async def test(r):
        await r.fight()
        await asyncio.sleep(0.1)
        r.mon.fusion.fight_at -= 29                 # perkelahian yang sama sudah 29 s dan masih terlihat
        r.mon._clip_at -= 29
        await r.fight()
        await asyncio.sleep(0.1)
        assert r.mon.fusion.fight_at > time.monotonic() - 5 and r.mon.clip is not None
        r.mon.on_sound("scream")
        await asyncio.sleep(0.1)
        assert [e["type"] for e in r.events] == ["fight", "distress"]       # satu catatan, satu alarm
        await r.fight()
        r.mon.on_sound("scream")
        await asyncio.sleep(0.1)
        assert len(r.events) == 2                   # alarmnya sudah berbunyi, tidak diulang
    run(test, tmp_path)


async def later(r, s):
    """Seolah `s` detik berlalu tanpa perkelahian."""
    m = r.mon
    for k in r.engine._last:
        r.engine._last[k] -= s
    m.fusion.signs = {k: v - s for k, v in m.fusion.signs.items()}
    if m.fusion.fight_at is not None:
        m.fusion.fight_at -= s
    if m._alarm:
        m._alarm = (m._alarm[0] - s, m._alarm[1])
    m._clip_at -= s
    m._seen -= s
    m.filter.hits = []
    m.tick()


@pytest.mark.parametrize("wait,cooldown", [(45, 60), (65, 60), (300, 600)])
def test_note_cooldown_never_mutes_the_alarm(tmp_path, wait, cooldown):
    async def t(r):
        r.cfg._data["alerts"]["cooldown_s"]["fight"] = cooldown     # bisa diubah dari dashboard
        await r.fight()
        await later(r, wait)
        assert r.types() == ["fight"] and r.mon.clip is None
        r.mon.on_sound("scream")
        await r.fight()
        assert r.types()[-1] == "distress" and r.types().count("distress") == 1
    run(t, tmp_path)


def test_simulated_note_does_not_mute_a_real_fight(tmp_path):
    async def t(r):
        await r.engine.emit("fight", {"test": True}, force=True)
        r.mon.on_sound("scream")
        await r.fight()
        assert r.types() == ["fight", "distress"]
    run(t, tmp_path)


def test_clip_of_a_long_fight_shows_how_it_began(tmp_path):
    async def t(r):
        now = time.monotonic()
        for i in range(81):                         # skor pertama yang cukup datang 3 detik setelah mulai
            r.mon.ring.push(b"x", now - 8 + i / 10)
        r.mon.ring.cut, cuts = (lambda f: lambda *a: cuts.append(a) or f(*a))(r.mon.ring.cut), []
        for s in range(12):
            r.mon.on_score(now - 3 + s, 0.9)
            await asyncio.sleep(0)
        assert [a[0] for a in cuts] == [now - 3] and r.mon.clip.frames[0][0] == pytest.approx(now - 8)
    run(t, tmp_path, clip_before_s=5, clip_after_s=5)


def test_recording_waits_for_an_unfinished_clip(tmp_path):
    async def t(r):
        r.mon._step()
        r.reader.feed(jpeg())
        await r.fight()
        r.state.update("recorder", active=True)
        r.mon._step()
        assert r.reader.cbs and r.mon.ring.latest()                     # potongan "sesudah" belum lengkap
        r.mon.ring._open[0].end = time.monotonic() - 1
        r.mon._step()
        assert r.reader.cbs == [] and r.mon.ring.latest() is None
    run(t, tmp_path, clip_after_s=5)


def test_candidate_clip_is_dropped_after_hold(tmp_path):
    async def t(r):
        r.mon.ring.push(jpeg(), time.monotonic() - 2.5)
        await r.fight()
        assert r.mon.clip is not None
        await asyncio.sleep(0.2)
        r.mon.tick()
        assert r.mon.clip is None and not list(r.store.root.rglob("*.mp4"))
    run(t, tmp_path, hold_s=0.2)


async def until(cond, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return False


@need_ffmpeg
def test_camera_to_alarm_with_clip(tmp_path):
    async def t(r):
        halt = threading.Event()

        def camera():
            while not halt.wait(1 / 15):
                r.reader.feed(jpeg())
        r.mon.start()
        th = threading.Thread(target=camera)
        th.start()
        try:
            assert await until(lambda: "fight" in r.types())
            assert r.state.get("fight")["active"] and r.state.get("fight")["prob"] == 0.9
            assert 3 <= r.state.get("fight")["fps"] <= 6
            r.hr(150)
            r.mon.tick()
            assert await until(lambda: any(u.get("video") for u in r.updates))
        finally:
            halt.set()
            th.join()
        up = next(u for u in r.updates if u.get("video"))
        ev = r.events[1]
        assert ev["type"] == "distress" and ev["video"] is None and up["id"] == ev["id"]
        assert up["video"] == (await r.db.get_event(ev["id"]))["video"] == f"clips/{ev['ts'][:10]}/{ev['ts'][11:19].replace(':', '')}_{ev['id']}.mp4"
        assert r.store.resolve(up["video"]).stat().st_size > 500
    run(t, tmp_path)


def test_stops_for_heat_recording_dead_camera_and_missing_model(tmp_path, monkeypatch):
    import guardian.fight.monitor as M
    monkeypatch.setattr(M, "TEMP_EVERY_S", 0.0)
    monkeypatch.setattr(M, "CAMERA_S", 0.4)

    async def t(r):
        st = lambda k: r.state.get("fight")[k]
        feeding = [True]

        async def camera():
            while True:
                if feeding[0]:
                    r.reader.feed(jpeg())
                await asyncio.sleep(0.05)
        cam = asyncio.ensure_future(camera())
        r.worker.prob = 0.1
        r.mon.start()
        assert await until(lambda: st("active"))

        r.temp = 68
        assert await until(lambda: not st("active")) and "panas" in st("why") and r.worker.closed
        r.temp = 65
        await asyncio.sleep(0.4)
        assert not st("active")                                     # baru mulai lagi di 64
        r.temp = 64
        assert await until(lambda: st("active")) and st("why") is None

        r.state.update("recorder", active=True)
        assert await until(lambda: not st("active")) and "rekam" in st("why").lower()
        assert r.mon.ring.latest() is None and r.reader.cbs == []
        r.state.update("recorder", active=False)
        assert await until(lambda: st("active"))

        feeding[0] = False
        assert await until(lambda: not st("active")) and "Kamera" in st("why") and st("prob") is None
        feeding[0] = True
        assert await until(lambda: st("active"))

        tmp_path.mkdir(exist_ok=True)
        (tmp_path / "m.onnx").unlink()
        assert await until(lambda: not st("active")) and "odel" in st("why")

        closed = r.worker.closed
        r.mon.set_mode("mati")
        assert await until(lambda: r.reader.cbs == [] and r.worker.closed >= closed) and st("why") is None
        n = len(r.worker.seen)
        await asyncio.sleep(0.5)
        assert len(r.worker.seen) == n
        cam.cancel()
    run(t, tmp_path)


def test_real_worker_reports_a_broken_model(tmp_path):
    pytest.importorskip("onnxruntime")

    async def t(r):
        mon = FightMonitor(r.cfg, r.state, r.bus, r.db, r.reader, r.engine, r.emergency, r.store, read_temp=lambda: None)
        mon.set_mode("vest")
        mon.start()
        for _ in range(200):
            r.reader.feed(jpeg())
            await asyncio.sleep(0.05)
            if "tidak bisa dimuat" in (r.state.get("fight")["why"] or ""):
                break
        assert "tidak bisa dimuat" in r.state.get("fight")["why"] and not r.state.get("fight")["active"]
        mon.stop()
        mon.join(5)
        assert mon.worker.proc is None
    run(t, tmp_path)


# ---------------- klip ----------------
@need_ffmpeg
@pytest.mark.parametrize("turn", [{}, {"rotate": 90}, {"rotate": 180}, {"rotate": 270}, {"flip": "h"}, {"flip": "v"},
                                  {"rotate": 90, "flip": "h"}, {"rotate": 180, "enabled": False}])
def test_clip_is_turned_like_the_dashboard(tmp_path, turn):
    from guardian.vision.preprocess import PreprocessConfig, Preprocessor
    img = np.zeros((240, 320, 3), np.uint8)
    img[:120, :160] = 255                           # satu sudut putih
    pre = PreprocessConfig.from_dict(turn)
    data = cv2.imencode(".jpg", img)[1].tobytes()
    (tmp_path / "k.mp4").write_bytes(asyncio.run(encode_mp4([(0.0, data), (0.5, data)], turn_filter(pre))))
    clip, want = cv2.VideoCapture(str(tmp_path / "k.mp4")).read()[1], Preprocessor(pre).apply(img)
    assert clip.shape == want.shape and np.abs(clip.astype(int) - want).mean() < 10


@need_ffmpeg
def test_mp4_keeps_real_time(tmp_path):
    """Gambar datang tidak teratur: gelap 2 s (rapat), lalu terang 3 s (jarang)."""
    frames = [(10 + i / 15, jpeg(30)) for i in range(30)] + [(12 + i / 2, jpeg(220)) for i in range(7)]
    mp4 = asyncio.run(encode_mp4(frames))
    f = tmp_path / "a.mp4"
    f.write_bytes(mp4)
    assert mp4.index(b"moov") < mp4.index(b"mdat")                  # bisa diputar sebelum terunduh semua
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(f)], capture_output=True, check=True).stdout)
    v = info["streams"][0]
    assert (v["codec_name"], v["pix_fmt"], v["width"], v["height"]) == ("h264", "yuv420p", 320, 240)
    assert float(v["duration"]) == pytest.approx(5, abs=0.15)
    cap = cv2.VideoCapture(str(f))
    levels = []
    while (got := cap.read())[0]:
        levels.append(got[1].mean())
    change = next(i for i, x in enumerate(levels) if x > 125) / cap.get(cv2.CAP_PROP_FPS)
    assert change == pytest.approx(2, abs=0.15)


# ---------------- event, teks, otomasi, pengaturan ----------------
def test_event_tables_and_texts():
    from guardian.engine.event_engine import ALARM_TYPES, NO_TELEGRAM, SEVERITY, SNAPSHOT_TYPES
    cfg = load_config()
    assert SEVERITY["fight"] == 1 and "fight" in NO_TELEGRAM and "fight" in SNAPSHOT_TYPES and "fight" not in ALARM_TYPES
    assert cfg.get("alerts.cooldown_s.fight") == 60 and "fight" in TITLES
    assert "fight" in B.EVENT_LABELS and "fight" in B.ADDED_LATER
    assert cfg.section("fight") == {"model": "../model/perkelahian/perkelahian.onnx", "fps": 5, "gap_s": 1, "warmup_s": 2, "threshold": 0.5,
                                    "need": 3, "window": 5, "window_s": 30, "clip_before_s": 5, "clip_after_s": 5, "hold_s": 30,
                                    "stop_c": 68, "resume_c": 64, "nice": 15, "cpus": [2, 3], "threads": 1}
    ev = {"type": "distress", "ts": "2027-01-02T10:00:00+07:00", "data": {"cause": "fight", "with": "hr"}}
    text = format_message(ev, None)
    assert "Perkelahian terlihat" in text and "detak jantung tinggi" in text
    assert "eriakan terdengar" not in text
    ev["data"] = {"label": "tangisan", "with": "weapon"}
    text = format_message(ev, None)
    assert "erkelahian terlihat" not in text and "benda tajam" in text
    for t in (TITLES["distress"], B.EVENT_LABELS["distress"]):
        assert "perkelahian" in t


@pytest.fixture
def web(tmp_path):
    from guardian.api.main import create_app
    cfg = load_config()
    cfg.set("storage.db", str(tmp_path / "g.db"))
    cfg.env.update(WEB_PASSWORD_HASH=bcrypt.hashpw(b"rahasia", bcrypt.gensalt(4)).decode(), SESSION_SECRET="uji")
    state, bus, db = State(), Bus(), Database(tmp_path / "g.db", cfg.tz)
    ctx = AppContext(cfg=cfg, state=state, bus=bus, db=db, snapshots=None, devices=Devices(db), clips=ClipStore(tmp_path / "clips"))
    ctx.fight = FightMonitor(cfg, state, bus, db, Reader(), None, None, ctx.clips, worker=Worker())
    app = create_app(ctx)
    with TestClient(app) as c:
        c.portal.call(db.init)
        c.ctx, c.app_ = ctx, app
        yield c
        c.portal.call(db.close)


def test_api_switch_and_rights(web):
    assert web.get("/api/fight").status_code == 401 and web.get("/clips/x.mp4").status_code == 401
    assert web.post("/api/login", json={"password": "rahasia", "name": "HP Ibu"}).status_code == 200
    got = web.get("/api/fight").json()
    assert got["mode"] == "mati" and [(m["id"], m["ok"]) for m in got["modes"]] == [("mati", True), ("vest", True), ("hp", False), ("gabungan", False)]
    assert got["modes"][0]["why"] is None and got["modes"][2]["why"]
    for mode in ("hp", "gabungan"):
        r = web.put("/api/fight", json={"mode": mode})
        assert r.status_code == 409 and "HP" in r.json()["detail"]
    assert web.put("/api/fight", json={"mode": "lain"}).status_code == 422
    assert web.put("/api/fight", json={"mode": "vest"}).json()["mode"] == "vest"
    assert web.portal.call(web.ctx.db.get_setting, "fight_mode") == "vest" and web.ctx.fight.mode == "vest"
    st = web.get("/api/status").json()["fight"]
    assert set(st) == {"mode", "active", "why", "prob", "fps", "ms"} and st["mode"] == "vest"

    code = web.post("/api/devices/invite", json={}).json()["code"]
    other = TestClient(web.app_)
    other.portal = web.portal
    assert other.post("/api/login", json={"password": code, "name": "HP Nenek"}).status_code == 200
    assert other.get("/api/fight").status_code == 200 and other.put("/api/fight", json={"mode": "mati"}).status_code == 403

    rel = web.ctx.clips.save(b"0123456789", "a1", web.ctx.cfg.now())
    r = other.get("/" + rel, headers={"Range": "bytes=2-4"})        # pemutar video meminta sepotong-sepotong
    assert (r.status_code, r.content, r.headers["content-type"]) == (206, b"234", "video/mp4")
    assert web.get("/clips/2027-01-01/tidak_ada.mp4").status_code == 404 and web.get("/clips/..%2f..%2fg.db").status_code == 404


def test_saved_mode_that_is_not_available_becomes_off(web):
    web.portal.call(web.ctx.db.set_setting, "fight_mode", "gabungan")
    web.portal.call(web.ctx.fight.load)
    assert web.ctx.fight.mode == "mati"
    web.portal.call(web.ctx.db.set_setting, "fight_mode", "vest")
    web.portal.call(web.ctx.fight.load)
    assert web.ctx.fight.mode == "vest"


# ---------------- database ----------------
def test_old_program_still_opens_this_database(tmp_path):
    for ref in ("smart-vest", "origin/smart-vest"):
        src = subprocess.run(["git", "show", f"{ref}:sbc/guardian/storage/db.py"], cwd=ROOT, capture_output=True, text=True)
        if src.returncode == 0:
            break
    else:
        pytest.skip("branch smart-vest tidak ada di salinan ini")
    (tmp_path / "db_lama.py").write_text(src.stdout)
    spec = importlib.util.spec_from_file_location("db_lama", tmp_path / "db_lama.py")
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    tz = load_config().tz

    def ev(i, type_):
        return {"id": i, "ts": "2027-01-02T10:00:00+07:00", "type": type_, "severity": 1, "data": {"cause": "fight"}}

    async def go():
        before = old.Database(tmp_path / "g.db", tz)                # database dari program lama ikut naik
        await before.init()
        await before.insert_event(ev("a", "panic"))
        await before.close()
        new = Database(tmp_path / "g.db", tz)
        await new.init()
        await new.insert_event(ev("b", "fight"))
        await new.set_event_video("b", "clips/x.mp4")
        await new.set_setting("fight_mode", "vest")
        assert [e["video"] for e in await new.list_events()] == ["clips/x.mp4", None]
        await new.close()
        back = old.Database(tmp_path / "g.db", tz)
        await back.init()
        assert back.replaced is None
        await back.insert_event(ev("c", "scream"))
        await back.set_event_audio("c", "audio/x.ogg")
        assert [e["id"] for e in await back.list_events()] == ["c", "b", "a"]
        await back.close()
    asyncio.run(go())


# ---------------- simulator ----------------
def test_simulator_plays_video_at_its_own_speed(tmp_path):
    from fake_vest import FakeCamera
    path = str(tmp_path / "v.avi")
    out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 30, (320, 240))
    for i in range(60):                                             # 2 s, makin terang
        out.write(np.full((240, 320, 3), i * 4, np.uint8))
    out.release()
    cam = FakeCamera(str(tmp_path / "cam"), fps=5, video=path)
    now = [1000.0]
    cam.clock = lambda: now[0]
    number = lambda: round(cv2.imdecode(np.frombuffer(cam._image(), np.uint8), 1).mean() / 4)
    seen = []
    for _ in range(5):
        seen.append(number())
        now[0] += 0.2
    assert seen == pytest.approx([0, 6, 12, 18, 24], abs=1)
    now[0] = 1002.5                                                 # habis: diputar lagi dari awal
    assert number() < 5
    now[0] += 0.5
    assert number() == pytest.approx(15, abs=5)
