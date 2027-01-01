import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from guardian.engine.rules import BatteryRule, HeartRateRule, band_offline_reason, camera_offline_reason
from guardian.engine.zones import ZoneTracker, haversine_m
from guardian.outputs.telegram import format_message
from guardian.sensors.power import pct_from_voltage
from guardian.state import State

CURVE = [[4.20, 100], [3.85, 60], [3.70, 30], [3.50, 10], [3.30, 0]]


def test_haversine():
    # 0.001 derajat lintang ~ 111 m
    assert abs(haversine_m(-7.28, 112.79, -7.281, 112.79) - 111.2) < 1


def test_zone_enter_transition():
    zt = ZoneTracker()
    zt.set_zones([{"id": 1, "name": "gang", "lat": -7.28, "lon": 112.79, "radius_m": 100, "active": True}])
    assert zt.update(-7.29, 112.79) == []            # luar
    assert len(zt.update(-7.2801, 112.79)) == 1     # masuk
    assert zt.update(-7.2802, 112.79) == []          # tetap di dalam
    assert zt.update(-7.29, 112.79) == []            # keluar
    assert len(zt.update(-7.28, 112.79)) == 1       # masuk lagi


def test_hr_sustain():
    rule = HeartRateRule()
    cfg = {"high_bpm": 120, "low_bpm": 45, "sustain_s": 10, "require_finger": True, "max_gap_s": 15}
    assert rule.update(130, True, 0, cfg) == []
    assert rule.update(130, True, 5, cfg) == []
    assert rule.update(130, False, 7, cfg) == []     # jari lepas -> reset
    assert rule.update(130, True, 8, cfg) == []
    out = rule.update(130, True, 18, cfg)
    assert out and out[0][0] == "hr_high"
    assert rule.update(0, True, 30, cfg) == []        # bpm 0 bukan hr_low


def test_battery_pct_and_rule():
    assert pct_from_voltage(4.25, 1, CURVE) == 100
    assert pct_from_voltage(3.775, 1, CURVE) == 45
    assert pct_from_voltage(7.4, 2, CURVE) == 30
    assert pct_from_voltage(3.0, 1, CURVE) == 0
    rule = BatteryRule()
    cfg = {"low_pct": 20, "critical_pct": 8, "shutdown_pct": 5}
    assert rule.update(50, cfg) == []
    assert rule.update(19, cfg) == ["battery_low"]
    assert rule.update(18, cfg) == []
    assert rule.update(7, cfg) == ["battery_critical"]
    assert rule.update(4, cfg) == ["shutdown"]
    assert rule.update(30, cfg) == []
    assert rule.update(6, cfg) == ["battery_critical"]   # langsung kritis: low tidak ikut dikirim


def test_hr_sustain_resets_after_data_gap():
    """Satu sampel tinggi setelah band lama terputus tidak boleh langsung memicu alarm."""
    rule = HeartRateRule()
    cfg = {"high_bpm": 120, "low_bpm": 45, "sustain_s": 10, "max_gap_s": 5}
    assert rule.update(130, True, 0, cfg) == []
    assert rule.update(130, True, 60, cfg) == []
    for t in range(61, 70):
        assert rule.update(130, True, t, cfg) == []
    assert rule.update(130, True, 70, cfg)[0][0] == "hr_high"


def test_offline_reason():
    st = State().snapshot()
    assert camera_offline_reason(st, 10, 15, 0, 30) == "starting"
    assert camera_offline_reason(st, 40, 15, 0, 30) == "usb"
    st["stream"]["connected"] = True
    assert camera_offline_reason(st, 40, 15, 0, 30) == "no_frame"
    st["camera"]["cam_ok"] = False
    assert camera_offline_reason(st, 40, 15, 0, 30) == "sensor"
    st["stream"]["last_frame"] = 39
    assert camera_offline_reason(st, 40, 15, 0, 30) is None

    assert band_offline_reason(st, 10, 30, 0, 60) == "starting"
    assert band_offline_reason(st, 90, 30, 0, 60) == "ble"
    st["band"]["connected"] = True
    assert band_offline_reason(st, 90, 30, 0, 60) == "no_data"
    st["band"]["last_data"] = 80
    assert band_offline_reason(st, 90, 30, 0, 60) is None


def test_telegram_format():
    ev = {"type": "panic", "ts": "2026-11-22T09:30:12+07:00", "lat": -7.28, "lon": 112.79, "loc_src": "gps",
          "data": {"bpm": 128, "loc_age_s": 3}}
    msg = format_message(ev, ZoneInfo("Asia/Jakarta"))
    assert "Tombol darurat" in msg
    assert "22-11-2026 09:30:12" in msg
    assert "q=-7.2800,112.7900 (GPS vest, 3 dtk lalu)" in msg
    assert "128 bpm" in msg


def test_db_roundtrip(tmp_path):
    from guardian.storage.db import Database

    async def run():
        tz = ZoneInfo("Asia/Jakarta")
        db = Database(tmp_path / "t.db", tz)
        await db.init()
        now = datetime.now(tz).isoformat(timespec="seconds")
        await db.insert_event({"id": "a1", "ts": now, "type": "panic", "severity": 3, "data": {"x": 1},
                               "lat": None, "lon": None, "loc_src": "none", "snapshot": None})
        assert await db.unacked_alarms() == 1
        assert (await db.list_events())[0]["data"] == {"x": 1}
        await db.ack_event("a1")
        assert await db.unacked_alarms() == 0
        zid = await db.add_zone("z", -7.28, 112.79, 100)
        await db.update_zone(zid, {"active": False})
        assert (await db.list_zones())[0]["active"] is False
        await db.outbox_add(now, {"event": {"id": "a1"}})
        rows = await db.outbox_list()
        await db.outbox_delete(rows[0]["id"])
        assert await db.outbox_count() == 0
        await db.set_setting("k", {"a": 1})
        assert await db.get_setting("k") == {"a": 1}
        await db.close()

    asyncio.run(run())


class _FakeCfg:
    def __init__(self, power: dict):
        self.p = power

    def section(self, name):
        return self.p

    def get(self, path, default=None):
        return self.p.get(path.split(".", 1)[1], default)


def _monitor(volt, **extra):
    from guardian.sensors.power import PowerMonitor
    cfg = _FakeCfg({"fake_voltage": volt, "cells": 1, "curve": CURVE, "min_samples": 3, **extra})
    return PowerMonitor(cfg, State(), bus=None)


def test_power_ignores_implausible_voltage():
    # INA219 tanpa baterai terbaca ~0 V: tidak boleh dianggap baterai 0 % (dulu memicu shutdown)
    m = _monitor(0.0)
    assert all(m.sample() is None for _ in range(20))


def test_power_waits_for_min_samples():
    m = _monitor(3.4)
    assert m.sample() is None and m.sample() is None
    data = m.sample()
    assert data is not None and data["pct"] < 8


def test_panic_button_records_raw_state(monkeypatch):
    """Loop panic button berjalan dengan GPIO palsu dan mengisi data mentah diagnostik."""
    import guardian.hw_gpio as hw
    from guardian.sensors.panic_button import PanicButton

    class FakeBtn:
        def __init__(self, chip, line, **kw):
            self.nc = kw.get("normally_closed")

        def wait_edge(self, timeout):
            pb._stop.set()  # satu putaran saja
            return False

        def level_high(self):
            return False

        def is_pressed(self):
            return False

        def close(self):
            pass

    monkeypatch.setattr(hw, "InputButton", FakeBtn)
    st = State()
    pb = PanicButton("gpiochip0", 5, 50, lambda: None, state=st, button_type="nc")
    pb.run()
    assert st.get("raw")["panic"]["pressed"] is False
    p = st.get("panic")
    assert p["ok"] is True and p["type"] == "nc" and p["noise_count"] == 0


def test_gps_records_raw_line():
    from guardian.sensors.gps import GpsReader
    st = State()
    GpsReader("/dev/null", 9600, st).handle_sentence("$GPGGA,,,,,,0,00,,,M,,M,,*66")
    raw = st.get("raw")["gps"]
    assert raw["lines"] == 1 and raw["last_line"].startswith("$GPGGA")
