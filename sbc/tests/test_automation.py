import asyncio
import shutil
import struct
import time
import wave
from zoneinfo import ZoneInfo

import pytest

from guardian.automation import blocks as B
from guardian.automation.runner import AutomationRunner, compare, time_between
from guardian.bus import Bus
from guardian.config import Config
from guardian.engine.event_engine import EventEngine, SEVERITY
from guardian.outputs.sound_library import SoundError, SoundLibrary
from guardian.state import State
from guardian.storage.db import Database


# ---------------- perangkat palsu ----------------
class FakeSpeaker:
    def __init__(self):
        self.calls = []

    def play(self, name, priority=1):
        self.calls.append(("play", name, priority))

    def stop_playback(self):
        self.calls.append(("stop",))


class FakeTelegram:
    enabled = True

    def __init__(self):
        self.calls = []

    async def notify(self, ev):
        self.calls.append(("notify", ev["type"]))
        return True

    async def send_text(self, text):
        self.calls.append(("text", text))

    async def send_photo(self, jpeg, caption):
        self.calls.append(("photo", caption))

    async def send_location(self, lat, lon):
        self.calls.append(("location", lat, lon))


class FakeLibrary:
    def exists(self, sid):
        return sid.endswith(".wav") or sid.startswith("custom:")


CFG = {"timezone": "Asia/Jakarta", "alerts": {"cooldown_s": {k: 0 for k in SEVERITY}},
       "automation": {"max_steps": 2000, "max_wait_s": 5}, "gps": {"stale_s": 30}}


async def make(tmp_path, enabled=None, workspace=None):
    cfg = Config(CFG, tmp_path)
    state, bus = State(), Bus()
    bus.bind(asyncio.get_running_loop())
    db = Database(tmp_path / "t.db", ZoneInfo("Asia/Jakarta"))
    await db.init()
    sp, tg = FakeSpeaker(), FakeTelegram()
    eng = EventEngine(cfg, state, bus, db, snapshots=None, telegram=tg, speaker=sp, frame_source=lambda: None)
    run = AutomationRunner(cfg, state, eng, sp, tg, FakeLibrary(), db)
    eng.automation = run
    if enabled is not None:
        warnings, errors = await run.save(enabled, workspace)
        assert not errors, errors
    return eng, run, sp, tg, state, db


async def settle(eng, run):
    for _ in range(5):
        await asyncio.sleep(0)
    await eng.flush_tasks() if hasattr(eng, "flush_tasks") else None
    if eng._tasks:
        await asyncio.wait(list(eng._tasks), timeout=2)
    await run.flush()


def ws(*tops):
    return {"blocks": {"languageVersion": 0, "blocks": list(tops)}}


def when_event(ev, *body, bid="r1"):
    hat = {"type": "guardian_when_event", "id": bid, "fields": {"EVENT": ev}}
    chain = B._chain(list(body))
    if chain:
        hat["inputs"] = {"DO": {"block": chain}}
    return hat


def num(v):
    return {"type": "math_number", "fields": {"NUM": v}}


def sensor(key):
    return {"type": "guardian_sensor_number", "fields": {"SENSOR": key}}


def cmp(op, a, b):
    return {"type": "logic_compare", "fields": {"OP": op}, "inputs": {"A": {"block": a}, "B": {"block": b}}}


def snd(name, prio="1"):
    return {"type": "guardian_play_sound", "fields": {"SOUND": name, "PRIORITY": prio}}


# ---------------- kesetaraan template default ----------------
@pytest.mark.parametrize("ev_type", list(B.EVENT_LABELS))
def test_default_template_equals_default_actions(tmp_path, ev_type):
    async def run_mode(sub, enabled):
        d = tmp_path / sub
        d.mkdir()
        eng, run, sp, tg, state, db = await make(d, enabled, None if enabled is None else B.default_workspace())
        await eng.emit(ev_type, {"x": 1}, force=True)
        await settle(eng, run)
        out = (sp.calls, tg.calls, state.value("alarm", "active"))
        await db.close()
        return out

    async def main():
        default = await run_mode("default", None)        # otomasi tidak pernah disimpan -> default
        custom = await run_mode("custom", True)           # template default aktif
        assert default == custom
    asyncio.run(main())


def test_disabled_uses_default_even_with_custom_rules(tmp_path):
    async def main():
        eng, run, sp, tg, *_ = await make(tmp_path, False, ws(when_event("panic", snd("custom:lari", "3"))))
        await eng.emit("panic", {}, force=True)
        await eng.emit("weapon", {}, force=True)
        await settle(eng, run)
        # darurat: vest diam, sirenenya di HP orang tua; bunyi di vest hanya lewat aturan Otomasi
        assert [c[1] for c in sp.calls if c[0] == "play"] == ["weapon.wav"] and ("notify", "panic") in tg.calls
    asyncio.run(main())


def test_custom_rule_replaces_default(tmp_path):
    async def main():
        rule = when_event("weapon", snd("custom:lari", "3"),
                          {"type": "guardian_telegram_text", "fields": {"TEXT": "Bahaya {objek} {akurasi} {x}"}})
        eng, run, sp, tg, *_ = await make(tmp_path, True, ws(rule))
        await eng.emit("weapon", {"label": "pisau", "conf": 0.87}, force=True)
        await settle(eng, run)
        assert sp.calls == [("play", "custom:lari", 3)]
        assert tg.calls == [("text", "Bahaya pisau 87% {x}")]   # placeholder tak dikenal dibiarkan
        assert run.run_log[-1]["error"] is None
        await eng.emit("panic", {}, force=True)                 # tidak ada aturan panic -> tidak ada aksi
        await settle(eng, run)
        assert len(sp.calls) == 1
    asyncio.run(main())


# ---------------- interpreter ----------------
def test_if_else_compare_and_logic(tmp_path):
    async def main():
        cond = {"type": "logic_operation", "fields": {"OP": "AND"}, "inputs": {
            "A": {"block": cmp("GTE", {"type": "guardian_event_number", "fields": {"KEY": "conf_pct"}}, num(80))},
            "B": {"block": {"type": "logic_negate", "inputs": {"BOOL": {"block": {"type": "logic_boolean",
                                                                                   "fields": {"BOOL": "FALSE"}}}}}}}}
        iff = {"type": "controls_if", "extraState": {"hasElse": True},
               "inputs": {"IF0": {"block": cond}, "DO0": {"block": snd("tinggi.wav")},
                          "ELSE": {"block": snd("rendah.wav")}}}
        eng, run, sp, *_ = await make(tmp_path, True, ws(when_event("weapon", iff)))
        await eng.emit("weapon", {"conf": 0.9}, force=True)
        await eng.emit("weapon", {"conf": 0.5}, force=True)
        await settle(eng, run)
        assert [c[1] for c in sp.calls] == ["tinggi.wav", "rendah.wav"]
    asyncio.run(main())


def test_compare_and_time_between():
    assert compare("GT", 130, 110) and not compare("GT", None, 110)
    assert compare("EQ", "Pisau ", "pisau")
    assert time_between("18:00", "05:00", 23 * 60) and time_between("18:00", "05:00", 4 * 60)
    assert not time_between("18:00", "05:00", 12 * 60)
    assert time_between("08:00", "17:00", 8 * 60) and not time_between("08:00", "17:00", 17 * 60)


def test_repeat_capped_and_wait_limit(tmp_path):
    async def main():
        rep = {"type": "controls_repeat_ext", "inputs": {"TIMES": {"block": num(999)}, "DO": {"block": snd("a.wav")}}}
        wait = {"type": "guardian_wait", "fields": {"SECONDS": 60}}  # max_wait_s = 5
        eng, run, sp, *_ = await make(tmp_path, True, ws(when_event("panic", rep, wait, snd("b.wav"))))
        await eng.emit("panic", {}, force=True)
        await settle(eng, run)
        assert len([c for c in sp.calls if c[1] == "a.wav"]) == B.MAX_REPEAT
        assert not any(c[1] == "b.wav" for c in sp.calls)       # berhenti di blok tunggu
        assert "tunggu" in run.run_log[-1]["error"]
    asyncio.run(main())


def test_step_limit(tmp_path):
    async def main():
        CFG2 = {**CFG, "automation": {"max_steps": 10, "max_wait_s": 5}}
        cfg = Config(CFG2, tmp_path)
        eng, run, sp, *_ = await make(tmp_path)
        run.cfg = cfg
        rep = {"type": "controls_repeat_ext", "inputs": {"TIMES": {"block": num(20)}, "DO": {"block": snd("a.wav")}}}
        run.apply(True, ws(when_event("panic", rep)))
        await eng.emit("panic", {}, force=True)
        await settle(eng, run)
        assert "langkah" in run.run_log[-1]["error"] and len(sp.calls) < 20
    asyncio.run(main())


def test_validate_errors_and_warnings():
    _, _, errors = B.validate(ws({"type": "evil_exec_python", "id": "x"}))
    assert errors and "tidak dikenal" in errors[0]
    bad_time = when_event("weapon", {"type": "controls_if", "inputs": {"IF0": {"block": {
        "type": "guardian_time_between", "fields": {"FROM": "25:00", "TO": "05:00"}}}}})
    assert B.validate(ws(bad_time))[2]
    _, warnings, errors = B.validate(ws(when_event("weapon", snd("custom:hilang"))), lambda s: False)
    assert not errors
    assert any("panic" in w for w in warnings) and any("custom:hilang" in w for w in warnings)
    _, warnings, _ = B.validate(B.default_workspace(), lambda s: True)
    assert warnings == []


def test_condition_rule_sustain_edge_cooldown(tmp_path):
    async def main():
        hat = {"type": "guardian_when_condition", "id": "c1", "fields": {"SUSTAIN": 5, "COOLDOWN": 0},
               "inputs": {"COND": {"block": cmp("GT", sensor("bpm"), num(110))}, "DO": {"block": snd("hr.wav")}}}
        eng, run, sp, tg, state, _ = await make(tmp_path, True, ws(when_event("panic", {
            "type": "guardian_notify_event"}), hat))
        state.update("hr", bpm=130, finger=True, ts=time.time())
        assert run.tick(0) == [] and run.tick(4) == []
        assert run.tick(5) == ["c1"]
        assert run.tick(20) == []                     # masih benar: tidak memicu berulang
        state.update("hr", bpm=80)
        run.tick(21)
        state.update("hr", bpm=130)
        assert run.tick(22) == [] and run.tick(27) == ["c1"]   # pulih lalu naik lagi -> sustain ulang
        await settle(eng, run)
        assert [c[1] for c in sp.calls] == ["hr.wav", "hr.wav"]
    asyncio.run(main())


def test_condition_cooldown(tmp_path):
    async def main():
        hat = {"type": "guardian_when_condition", "id": "c1", "fields": {"SUSTAIN": 0, "COOLDOWN": 60},
               "inputs": {"COND": {"block": {"type": "guardian_sensor_bool", "fields": {"SENSOR": "alarm_active"}}},
                          "DO": {"block": snd("x.wav")}}}
        eng, run, sp, tg, state, _ = await make(tmp_path, True, ws(hat))
        state.update("alarm", active=True)
        assert run.tick(0) == ["c1"]
        state.update("alarm", active=False)
        run.tick(1)
        state.update("alarm", active=True)
        assert run.tick(2) == []                      # masih cooldown
        state.update("alarm", active=False)
        run.tick(70)
        state.update("alarm", active=True)
        assert run.tick(71) == ["c1"]
        await settle(eng, run)
    asyncio.run(main())


def test_record_event_then_notify_no_loop(tmp_path):
    async def main():
        hat = {"type": "guardian_when_start", "id": "s1", "inputs": {"DO": {"block": B._chain([
            {"type": "guardian_record_event", "fields": {"TITLE": "Mulai {jam}", "LEVEL": 2}},
            {"type": "guardian_notify_event"}])}}}
        rule_custom = when_event("panic", snd("panic.wav"), bid="p")
        eng, run, sp, tg, state, db = await make(tmp_path, True, ws(hat, rule_custom))
        run.on_start()
        await settle(eng, run)
        evs = await db.list_events()
        assert len(evs) == 1 and evs[0]["type"] == "custom" and evs[0]["severity"] == 2
        assert tg.calls == [("notify", "custom")]
        assert sp.calls == []                         # event custom tidak memicu aturan/aksi lain
    asyncio.run(main())


def test_saved_invalid_workspace_falls_back_to_default(tmp_path):
    async def main():
        eng, run, sp, tg, state, db = await make(tmp_path)
        await db.set_setting("automation", {"enabled": True, "workspace": ws({"type": "nope"})})
        await run.load()
        assert not run.active
        await eng.emit("weapon", {}, force=True)
        await settle(eng, run)
        assert ("play", "weapon.wav", 2) in sp.calls
    asyncio.run(main())


# ---------------- pustaka suara ----------------
def _wav_bytes(seconds=0.2, rate=8000):
    import io
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", 1000) * int(seconds * rate))
    return buf.getvalue()


def test_sound_library_resolve_safety(tmp_path):
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "panic.wav").write_bytes(_wav_bytes())
    lib = SoundLibrary(tmp_path / "b", tmp_path / "c")
    assert lib.resolve("panic.wav") is not None
    for bad in ("../b/panic.wav", "custom:../x", "custom:A B", "/etc/passwd", ".wav", "custom:"):
        assert lib.resolve(bad) is None
    with pytest.raises(SoundError):
        lib.delete("panic.wav")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg tidak ada")
def test_sound_library_add_converts(tmp_path):
    lib = SoundLibrary(tmp_path / "b", tmp_path / "c")
    info = lib.add("Lari ke Keramaian!", _wav_bytes())
    assert info["id"] == "custom:lari_ke_keramaian" and 0.1 < info["duration_s"] < 0.4
    with wave.open(str(lib.resolve(info["id"])), "rb") as w:
        assert (w.getnchannels(), w.getframerate(), w.getsampwidth()) == (1, 44100, 2)
    with pytest.raises(SoundError):
        lib.add("lari ke keramaian", _wav_bytes())          # sudah ada
    with pytest.raises(SoundError):
        lib.add("rusak", b"bukan audio sama sekali" * 50)
    assert [s["id"] for s in lib.list()] == ["custom:lari_ke_keramaian"]
    lib.delete(info["id"])
    assert lib.list() == []


# ---------------- penguatan suara ----------------
def _quiet_with_silence(path, amp=0.03, rate=44100):
    import math
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        sil = b"\x00\x00" * rate                      # 1 s hening di awal & akhir
        tone = b"".join(struct.pack("<h", int(32767 * amp * math.sin(2 * math.pi * 800 * i / rate)))
                        for i in range(rate * 2))
        w.writeframes(sil + tone + sil)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg tidak ada")
def test_enhance_quiet_sound(tmp_path):
    from guardian.outputs.sound_library import loudness
    lib = SoundLibrary(tmp_path / "b", tmp_path / "c")
    (tmp_path / "c").mkdir()
    p = tmp_path / "c" / "pelan.wav"
    _quiet_with_silence(p)
    r = lib.reenhance("custom:pelan")
    # sangat pelan: penguatan mentok di batas 12 dB (sengaja, agar tidak pecah), loudness naik ~12 LU
    assert r["lufs_before"] < -25 and r["gain_db"] == 12 and r["lufs_after"] >= r["lufs_before"] + 10
    lufs, peak = loudness(p)
    assert peak <= -0.3
    assert 1.9 < r["duration_s"] < 2.3                   # hening tepi terpotong, nada tetap utuh
    with pytest.raises(SoundError):
        lib.reenhance("panic.wav")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg tidak ada")
def test_enhance_idempotent_on_loud_sound(tmp_path):
    lib = SoundLibrary(tmp_path / "b", tmp_path / "c")
    (tmp_path / "c").mkdir()
    _quiet_with_silence(tmp_path / "c" / "keras.wav", amp=0.9)
    first = lib.reenhance("custom:keras")
    again = lib.reenhance("custom:keras")
    assert first["lufs_after"] >= -10.5 and again["gain_db"] == 0


def test_stale_hr_is_not_used(tmp_path):
    """Sensor putus: detak terakhir tidak boleh ikut ke event, teks, maupun aturan."""
    async def main():
        eng, run, _, _, state, _ = await make(tmp_path)
        state.update("hr", bpm=135, finger=True, ts=time.time())
        assert (await eng.emit("panic", force=True))["data"]["bpm"] == 135
        assert run.sensor_number("bpm") == 135 and run.sensor_bool("finger")
        state.update("hr", ts=time.time() - 31)
        ev = await eng.emit("panic", force=True)
        assert "bpm" not in ev["data"]
        assert run.sensor_number("bpm") == 0 and not run.sensor_bool("finger")
        assert run.template_vars(ev)["bpm"] == "-"
    asyncio.run(main())


# ---------------- aturan dari sebelum smart vest ----------------
def test_migrate_glasses_workspace():
    led = {"type": "guardian_led", "fields": {"COLOR": "red"}}
    snd = {"type": "guardian_play_sound", "id": "s", "fields": {"SOUND": "offline.wav", "PRIORITY": "2"}}
    ws = {"blocks": {"blocks": [
        {"type": "guardian_when_event", "id": "a", "x": 20, "fields": {"EVENT": "glasses_offline"},
         "inputs": {"DO": {"block": {**led, "next": {"block": {**snd, "next": {"block": led}}}}}}},
        {"type": "guardian_when_condition", "id": "c", "fields": {"SUSTAIN": 1, "COOLDOWN": 1}, "inputs": {
            "COND": {"block": {"type": "guardian_sensor_bool", "fields": {"SENSOR": "glasses_online"}}},
            "DO": {"block": led}}},
        {**led, "id": "lepas"},
    ]}}
    before = repr(ws)
    new, notes = B.migrate(ws)
    assert repr(ws) == before                       # input tidak diubah
    rules, warnings, errors = B.validate(new)
    assert errors == []
    assert [r.event for r in rules] == ["camera_offline", "band_offline", None]
    assert len({r.id for r in rules}) == 3
    for r in rules[:2]:
        assert B.child(r.block, "DO")["type"] == "guardian_play_sound" and B.nxt(B.child(r.block, "DO")) is None
    assert B.child(rules[2].block, "COND")["fields"]["SENSOR"] == "camera_online"
    assert B.child(rules[2].block, "DO") is None
    assert any("LED" in n for n in notes) and any("dua aturan" in n for n in notes)
    assert B.migrate(new) == (new, [])              # aman dijalankan ulang
    assert B.migrate(None) == (None, [])


def test_default_workspace_needs_no_migration():
    ws = B.default_workspace()
    assert B.migrate(ws) == (ws, [])


def test_rules_saved_by_old_version_get_defaults_for_new_events(tmp_path):
    """Tanpa ini teriakan minta tolong diam saja bila aturan kustom aktif dan disimpan sebelum event itu ada."""
    async def go():
        *_, run, _sp, _tg, _state, db = await make(tmp_path)
        old = ws(when_event("panic", snd("a.wav")), when_event("scream", snd("b.wav"), bid="r2"))
        await db.set_setting("automation", {"enabled": True, "workspace": old})
        await run.load()
        ours = [t["fields"]["EVENT"] for t in run.workspace["blocks"]["blocks"]]
        assert ours == ["panic", "scream", "help_call", "distress", "fault", "child_battery"]         # milik user tidak diubah, listen tanpa aksi
        assert any("minta tolong" in w for w in run.warnings)
        # disimpan lagi tanpa aturan itu = keputusan user, jangan ditambahkan terus
        await run.save(True, ws(when_event("panic", snd("a.wav"))))
        await run.load()
        assert len(run.workspace["blocks"]["blocks"]) == 1
        await db.close()
    asyncio.run(go())
