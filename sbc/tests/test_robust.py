"""Bagian yang rusak tidak boleh melumpuhkan vest, dan orang tua harus tahu."""
import asyncio
import os
import sqlite3
import subprocess
import sys
import types
from pathlib import Path

import pytest

from guardian.bus import Bus
from guardian.config import Config, load_config
from guardian.engine import rules
from guardian.engine.rules import RuleRunner
from guardian.sensors.gps import GpsReader
from guardian.state import State
from guardian.storage.db import Database

SBC = Path(__file__).resolve().parent.parent


# ---------------- sensor ----------------
def test_ina219_failure_does_not_leak_files(monkeypatch):
    from guardian.sensors.power import PowerMonitor
    opened = []

    class SMBus:
        def __init__(self, _n):
            self.closed, self.n = False, 0
            opened.append(self)

        def write_i2c_block_data(self, *a):
            self.n += 1
            if len(opened) % 2 or self.n > 2:       # gagal saat dibuka, atau baru saat dibaca
                raise OSError("tidak menjawab")

        def close(self):
            self.closed = True
    monkeypatch.setitem(sys.modules, "smbus2", types.SimpleNamespace(SMBus=SMBus))
    st = State()
    m = PowerMonitor(Config({"power": {"enabled": True}}, Path(".")), st, None)
    for _ in range(6):
        assert m.sample() is None
    assert len(opened) == 6 and all(b.closed for b in opened) and st.value("power", "level") == "unknown"


def _nmea(body):
    c = 0
    for ch in body:
        c ^= ord(ch)
    return f"${body}*{c:02X}"


def test_gps_survives_broken_sentences_and_needs_checksum():
    st = State()
    g = GpsReader("x", 9600, st)
    good = "GPGGA,100000,0716.800,S,11247.400,E,1,08,1.0,5.0,M,0.0,M,,"
    for line in ("$GPGGA,100000,0716.8", _nmea("GPGGA,100000,07x6.800,S,11247.400,E,1,08,1.0,5.0,M,0.0,M,,"),
                 _nmea("GPGGA,100000,0716.800,S,11247.400,E,1,,abc,5.0,M,0.0,M,,"), "$" + good, "\x00\xff$", _nmea("GPRMC,1")):
        g.handle_sentence(line)
    assert st.value("gps_vest", "lat") is None
    g.handle_sentence(_nmea(good))
    assert st.value("gps_vest", "lat") == pytest.approx(-7.28)


# ---------------- pengaturan ----------------
def test_settings_reject_null_out_of_range_and_unknown_class():
    cfg = load_config(SBC)
    ok, bad = cfg.check_overrides(cfg.editable_view())                       # isi formulir tanpa perubahan selalu diterima
    assert bad == [] and ok["vision"]["classes"] == cfg.get("vision.classes")
    ok, bad = cfg.check_overrides({"vision": {"max_fps": "0.5", "classes": "Gunting, PISAU", "conf": float("nan"), "iou": None},
                                   "alerts": {"cooldown_s": {"panic": None, "weapon": "30", "x": 1}},
                                   "heart_rate": {"high_bpm": 9000, "low_bpm": "abc"}, "power": {"fake_voltage": ""},
                                   "telegram": {"enabled": False}, "mic": {"enabled": None}})
    assert ok == {"vision": {"max_fps": 0.5, "classes": ["gunting", "pisau"]}, "alerts": {"cooldown_s": {"weapon": 30}},
                  "power": {"fake_voltage": None}}
    assert set(bad) == {"vision.conf", "vision.iou", "alerts.cooldown_s.panic", "alerts.cooldown_s.x", "heart_rate.high_bpm",
                        "heart_rate.low_bpm", "telegram", "mic.enabled"}
    assert cfg.check_overrides({"vision": {"classes": "pisao"}}) == ({}, ["vision.classes"])
    assert cfg.check_overrides({"alerts": {"cooldown_s": None}}) == ({}, ["alerts.cooldown_s"])


def test_settings_reject_swapped_limits():
    cfg = load_config(SBC)                                                   # bawaan: detak 45 sampai 120, baterai 20/8/5
    hr = ["heart_rate.low_bpm", "heart_rate.high_bpm"]
    assert cfg.check_overrides({"heart_rate": {"low_bpm": 95, "high_bpm": 90, "sustain_s": 5}}) == ({"heart_rate": {"sustain_s": 5}}, hr)
    assert cfg.check_overrides({"heart_rate": {"low_bpm": 90, "high_bpm": 90}}) == ({}, hr)
    cfg.merge({"heart_rate": {"high_bpm": 80}})
    assert cfg.check_overrides({"heart_rate": {"low_bpm": 95}}) == ({}, hr[:1])      # dibandingkan dengan yang sudah berlaku
    assert cfg.check_overrides({"power": {"low_pct": 10, "critical_pct": 40}})[1] == ["power.critical_pct", "power.low_pct"]
    assert cfg.check_overrides({"power": {"critical_pct": 6, "shutdown_pct": 7}})[1] == ["power.shutdown_pct", "power.critical_pct"]
    assert cfg.check_overrides({"vision": {"temporal_n": 4, "temporal_m": 4}})[1] == []
    assert cfg.check_overrides({"vision": {"temporal_n": 6, "temporal_m": 5}})[1] == ["vision.temporal_n", "vision.temporal_m"]


@pytest.mark.parametrize("phone,ok", [("0812-3456 789", True), ("+62 812 3456", True), ("(031) 555.1234", True), (" ", True),
                                      ("abc", False), ("12", False), ("0812345abc", False), ("++62812345", False)])
def test_parent_phone_must_be_dialable(phone, ok):
    clean, bad = load_config(SBC).check_overrides({"child": {"parent_phone": phone}})
    assert (bad == []) is ok and (not ok or clean == {"child": {"parent_phone": phone.strip()}})


@pytest.mark.parametrize("roi", ["abcd", ["abc"], [0.1, 0.1], [0.1, 0.1, 0.9, float("nan")], [0.1, 0.1, None, 0.5], 5])
def test_bad_crop_area_is_explained(roi):
    from guardian.vision.preprocess import PreprocessConfig
    with pytest.raises(ValueError, match="empat angka dari 0 sampai 1"):
        PreprocessConfig.from_dict({"roi": roi})


def test_automation_text_keeps_stray_braces():
    from guardian.automation.runner import AutomationRunner
    r = AutomationRunner.__new__(AutomationRunner)
    r.template_vars = lambda ev: {"jam": "10:00"}
    assert r.render("{jam} {tak_ada} { } {0.__class__} }{", None) == "10:00 {tak_ada} { } {0.__class__} }{"


# ---------------- gangguan dikabarkan ----------------
class Eng:
    def __init__(self):
        self.sent, self.cool = [], set()

    async def emit(self, type_, data=None, cooldown_key=None, **_):
        if cooldown_key in self.cool:
            return None
        self.sent.append((cooldown_key or type_, data))
        return {"id": "x"}


def test_faults_reported_once_and_again_after_cooldown(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(rules.time, "monotonic", lambda: clock[0])
    st, eng = State(), Eng()
    st.started = 0
    st.update("vision", enabled=True, model_ok=True)
    st.update("mic", enabled=True, model_ok=True, hw_ok=True)
    st.update("power", level="normal")
    st.update("stream", connected=True, last_frame=4e9)
    r = RuleRunner(Config({"gps": {"enabled": False}}, Path(".")), st, Bus(), eng, None)

    def run(s):
        for _ in range(s):
            clock[0] += 1
            asyncio.run(r._tick())

    run(300)
    assert eng.sent == []
    st.update("stream", connected=False, last_frame=0)
    run(1)
    st.update("stream", connected=True, last_frame=4e9)                       # satu detik saja, misalnya jam melompat
    run(5)
    assert eng.sent == []
    st.update("stream", connected=False, last_frame=0)
    run(20)
    assert [k for k, _ in eng.sent] == ["camera_offline"]
    st.update("stream", connected=True, last_frame=4e9)
    run(3)
    eng.cool = {"camera_offline"}                                             # putus lagi selama cooldown
    st.update("stream", connected=False, last_frame=0)
    run(20)
    assert len(eng.sent) == 1
    eng.cool = set()
    run(5)
    assert [k for k, _ in eng.sent] == ["camera_offline"] * 2
    eng.sent.clear()
    st.update("stream", connected=True, last_frame=4e9)
    st.update("panic", enabled=True, ok=False)
    st.update("vision", model_ok=False)
    run(100)
    assert eng.sent == []
    run(200)
    assert sorted(k for k, _ in eng.sent) == ["fault:button", "fault:vision"] and "senjata" in dict(eng.sent)["fault:vision"]["what"]
    eng.sent.clear()
    st.update("child", paired=True, battery=12)
    run(10)
    assert eng.sent == [("child_battery", {"what": "Sisa 12%"})]


# ---------------- database dan start ----------------
def test_damaged_database_is_replaced_and_settings_saved(tmp_path):
    path = tmp_path / "g.db"

    async def main():
        db = Database(path, Config({}, tmp_path).tz)
        await db.init()
        await db.set_setting("devices", [{"id": "hp"}])
        for i in range(4000):
            await db.conn.execute("INSERT INTO hr_samples (ts, bpm, finger) VALUES (?, 80, 1)", (f"2027-01-01T{i}",))
        await db.close()
        assert db.replaced is None
        raw = bytearray(path.read_bytes())
        raw[-40000:-8000] = os.urandom(32000)                                 # isi tabel detak rusak
        path.write_bytes(raw)
        db = Database(path, Config({}, tmp_path).tz)
        await db.init()
        assert db.replaced.exists() and await db.get_setting("devices") == [{"id": "hp"}]
        await db.close()
        path.write_bytes(b"bukan database" * 1000)
        db = Database(path, Config({}, tmp_path).tz)
        await db.init()
        await db.set_setting("a", 1)
        assert await db.get_setting("devices") is None and await db.get_setting("a") == 1
        await db.close()
    asyncio.run(main())
    assert len(list(tmp_path.glob("g.db.rusak-*"))) >= 1


def test_locked_database_is_not_thrown_away(tmp_path):
    async def main():
        db = Database(tmp_path / "g.db", Config({}, tmp_path).tz)

        async def locked():
            raise sqlite3.OperationalError("database is locked")
        db._open = locked
        with pytest.raises(sqlite3.OperationalError):
            await db.init()
        assert db.replaced is None
    asyncio.run(main())


def test_start_error_ends_the_process():
    """Thread yang masih hidup tidak boleh menahan proses: systemd hanya memulai ulang proses yang mati."""
    code = ("import threading, time, asyncio, guardian.__main__ as m\n"
            "async def boom():\n"
            "    threading.Thread(target=time.sleep, args=(60,)).start()\n"
            "    raise OSError('rusak')\n"
            "m.amain = boom\nm.main()")
    r = subprocess.run([sys.executable, "-c", code], cwd=SBC, capture_output=True, text=True, timeout=30)
    assert r.returncode == 1 and "rusak" in r.stderr


def test_watchdog_beats_until_start_takes_too_long(monkeypatch):
    import guardian.__main__ as m
    beats = []
    monkeypatch.setattr(m.sysinfo, "notify_systemd", beats.append)
    monkeypatch.setattr(m, "START_MAX_S", 0.05)
    real = asyncio.sleep
    monkeypatch.setattr(m.asyncio, "sleep", lambda _s: real(0.01))

    async def main():
        await asyncio.wait_for(m.watchdog_task(asyncio.Event()), 5)           # tidak pernah siap -> berhenti berdenyut
        n, ready = len(beats), asyncio.Event()
        ready.set()
        t = asyncio.create_task(m.watchdog_task(ready))
        await real(0.3)
        assert not t.done() and len(beats) > n + 5
        t.cancel()
    asyncio.run(main())


def test_recording_stops_itself(tmp_path):
    from guardian.recorder import DatasetRecorder
    r = DatasetRecorder(tmp_path, tmp_path / "log.csv", State(), Config({}, tmp_path).tz)
    r.start({}, {})
    assert r.over_limit(60, 0) is None and "MB" in r.over_limit(60, 1e12)
    r.t_start -= 61
    assert "menit" in r.over_limit(60, 0)
