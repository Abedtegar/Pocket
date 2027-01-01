"""Aturan per jenis event (plan.md 7.1) dan RuleRunner yang menghubungkan bus -> EventEngine."""
from __future__ import annotations

import asyncio
import logging
import time

from ..location import stale_s
from .zones import ZoneTracker

log = logging.getLogger(__name__)


class SustainTracker:
    """Kondisi harus benar terus-menerus selama sustain_s sebelum memicu."""

    def __init__(self) -> None:
        self.since: float | None = None

    def update(self, cond: bool, now: float, sustain_s: float) -> bool:
        if not cond:
            self.since = None
            return False
        if self.since is None:
            self.since = now
        if now - self.since >= sustain_s:
            self.since = now  # picu lagi setelah sustain_s berikutnya (dibatasi cooldown)
            return True
        return False


class HeartRateRule:
    def __init__(self) -> None:
        self.high = SustainTracker()
        self.low = SustainTracker()
        self.last: float | None = None

    def update(self, bpm: int, finger: bool, now: float, cfg: dict) -> list[tuple[str, dict]]:
        valid = finger or not cfg.get("require_finger", True)
        sustain = float(cfg.get("sustain_s", 10))
        # jeda data (band terputus) -> hitungan "bertahan N detik" mulai dari nol lagi
        if self.last is not None and now - self.last > float(cfg.get("max_gap_s", 5)):
            self.high.since = self.low.since = None
        self.last = now
        out = []
        if self.high.update(valid and bpm > float(cfg.get("high_bpm", 120)), now, sustain):
            out.append(("hr_high", {"bpm": bpm, "threshold": cfg.get("high_bpm"), "sustain_s": sustain}))
        if self.low.update(valid and 0 < bpm < float(cfg.get("low_bpm", 45)), now, sustain):
            out.append(("hr_low", {"bpm": bpm, "threshold": cfg.get("low_bpm"), "sustain_s": sustain}))
        return out


class BatteryRule:
    """Memicu sekali saat melewati ambang turun; aktif kembali setelah naik 3% di atas ambang."""

    HYST = 3

    def __init__(self) -> None:
        self.armed = {"battery_low": True, "battery_critical": True, "shutdown": True}

    def update(self, pct: int, cfg: dict) -> list[str]:
        out = []
        for key, thr_key in (("battery_low", "low_pct"), ("battery_critical", "critical_pct"),
                             ("shutdown", "shutdown_pct")):
            thr = float(cfg.get(thr_key, 0))
            if pct < thr and self.armed[key]:
                self.armed[key] = False
                out.append(key)
            elif pct >= thr + self.HYST:
                self.armed[key] = True
        if "battery_critical" in out and "battery_low" in out:
            out.remove("battery_low")
        return out


class TransitionRule:
    """Memicu sekali saat kondisi 'buruk' mulai; aktif kembali saat kondisi pulih."""

    def __init__(self) -> None:
        self.bad = False

    def update(self, bad: bool) -> bool:
        fired = bad and not self.bad
        self.bad = bad
        return fired


def camera_offline_reason(st: dict, now: float, timeout: float, started: float, grace: float) -> str | None:
    """Alasan kamera offline, "starting" selama jeda awal, atau None bila online."""
    s = st["stream"]
    last = s.get("last_frame")
    if last is not None and now - last <= timeout:
        return None
    if last is None and now - started < grace:
        return "starting"
    if not s.get("connected"):
        return "usb"           # port USB tidak ada / terputus
    return "sensor" if st["camera"].get("cam_ok") is False else "no_frame"


def band_offline_reason(st: dict, now: float, timeout: float, started: float, grace: float) -> str | None:
    """Alasan band offline, "starting" selama jeda awal, atau None bila online."""
    last = st["band"].get("last_data")
    if last is not None and now - last <= timeout:
        return None
    if last is None and now - started < grace:
        return "starting"
    return "no_data" if st["band"].get("connected") else "ble"


class RuleRunner:
    def __init__(self, cfg, state, bus, engine, db, before_tick=lambda: None):
        self.before_tick = before_tick      # memperbarui lokasi terpilih (location.py) sebelum aturan dibaca
        self.cfg = cfg
        self.state = state
        self.bus = bus
        self.engine = engine
        self.db = db
        self.hr = HeartRateRule()
        self.battery = BatteryRule()
        self.camera_offline = TransitionRule()
        self.band_offline = TransitionRule()
        self.gps_lost = TransitionRule()
        self.zones = ZoneTracker()
        self._last_hr_store = 0.0
        self._last_gps_store = 0.0
        self._stored_fix = None
        self._zone_src: str | None = None
        self._zone_fix = None
        self._zone_points = 2
        self._last_power_store = 0.0
        self._shutdown_started = False

    async def start(self) -> None:
        await self.reload_zones()
        self.bus.on("hr", self._on_hr)
        self.bus.on("power", self._on_power)

    async def reload_zones(self) -> None:
        self.zones.set_zones(await self.db.list_zones())

    # ---- handler bus ----
    async def _on_hr(self, msg: dict) -> None:
        now = time.time()
        for typ, data in self.hr.update(msg["bpm"], msg["finger"], now, self.cfg.section("heart_rate")):
            await self.engine.emit(typ, data)
        if now - self._last_hr_store >= 5:
            self._last_hr_store = now
            await self.db.add_hr(self.cfg.now_iso(), msg["bpm"], msg["finger"])

    async def _on_power(self, data: dict) -> None:
        now = time.time()
        p = self.cfg.section("power")
        for key in self.battery.update(data["pct"], p):
            info = {"pct": data["pct"], "voltage": data["voltage_median"]}
            if key == "shutdown":
                await self._shutdown(data)
            else:
                await self.engine.emit(key, info)
        if now - self._last_power_store >= 30:
            self._last_power_store = now
            await self.db.add_power(self.cfg.now_iso(), data["voltage"], data["current_a"],
                                    data["power_w"], data["pct"])

    async def _shutdown(self, data: dict) -> None:
        if self._shutdown_started:
            return
        self._shutdown_started = True
        p = self.cfg.section("power")
        dry = (not p.get("shutdown_enabled", True)) or p.get("fake_voltage") is not None
        log.critical("baterai %s%% < shutdown_pct -> shutdown aman%s", data["pct"], " (DRY RUN)" if dry else "")
        await self.engine.final_message(
            f"🔋 Baterai vest {data['pct']}% ({data['voltage_median']:.2f} V). "
            + ("Vest masih menyala tetapi bisa mati sewaktu-waktu. Segera isi daya." if dry
               else "Perangkat dimatikan untuk melindungi baterai."))
        if dry:
            log.warning("DRY RUN: perintah shutdown tidak dijalankan")
            self._shutdown_started = False
            return
        await self.engine.flush()
        cmd = p.get("shutdown_command") or ["sudo", "/sbin/shutdown", "-h", "now"]
        proc = await asyncio.create_subprocess_exec(*cmd)
        await proc.wait()

    # ---- pemeriksaan periodik (1 Hz) ----
    async def periodic(self) -> None:
        while True:
            try:
                await self._tick()
            except Exception:
                log.exception("rule tick gagal")
            await asyncio.sleep(1.0)

    async def _tick(self) -> None:
        now = time.time()
        self.before_tick()
        st = self.state.snapshot()
        await self._check_link("camera", camera_offline_reason, self.camera_offline, st, now)
        if st["band"].get("enabled"):
            await self._check_link("band", band_offline_reason, self.band_offline, st, now)

        # GPS
        gps = st["gps"]
        if self.cfg.get("gps.enabled", True) or gps.get("enabled"):
            stale = stale_s(self.cfg, gps.get("src"))
            fix_ts = gps.get("fix_ts")
            fresh = fix_ts is not None and now - fix_ts <= stale and gps.get("fix")
            in_grace = now - self.state.started < stale
            if self.gps_lost.update(not fresh and not in_grace):
                age = None if fix_ts is None else int(now - fix_ts)
                await self.engine.emit("gps_lost", {"last_fix_age_s": age})
            if fresh and self._zone_ready(gps):
                for z in self.zones.update(gps["lat"], gps["lon"]):
                    await self.engine.emit("zone_enter", {"zone_id": z["id"], "zone": z["name"],
                                                          "radius_m": z["radius_m"],
                                                          "distance_m": z["distance_m"]},
                                           cooldown_key=f"zone_enter:{z['id']}")
            if fresh and now - self._last_gps_store >= 10 and fix_ts != self._stored_fix:
                self._last_gps_store, self._stored_fix = now, fix_ts
                await self.db.add_gps(self.cfg.now_iso(), gps["lat"], gps["lon"], gps.get("sats") or 0,
                                      gps.get("hdop"), gps.get("src") or "gps", gps.get("acc_m"))

    def _zone_ready(self, gps: dict) -> bool:
        """Zona tidak diperiksa dengan lokasi yang terlalu kasar, dan setelah sumber berganti (HP anak <-> GPS vest)
        baru diperiksa pada titik kedua dari sumber yang sama: selisih dua alat bukan perpindahan anak."""
        src, fix = gps.get("src"), gps.get("fix_ts")
        if src != self._zone_src:
            self._zone_points = 0 if self._zone_src else 2
            self._zone_src, self._zone_fix = src, None
        if fix != self._zone_fix:
            self._zone_fix = fix
            self._zone_points += 1
        return self._zone_points >= 2 and (gps.get("acc_m") or 0) <= float(self.cfg.get("child.max_acc_m", 100))

    async def _check_link(self, name: str, reason_of, rule: TransitionRule, st: dict, now: float) -> None:
        c = self.cfg.section(name)
        reason = reason_of(st, now, float(c.get("offline_timeout_s", 15)), self.state.started,
                           float(c.get("startup_grace_s", 30)))
        self.state.update(name, online=reason is None, offline_reason=reason)
        if rule.update(reason not in (None, "starting")):
            await self.engine.emit(f"{name}_offline", {"reason": reason})
