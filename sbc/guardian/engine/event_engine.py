"""Event engine: cooldown, severity, lokasi, snapshot, simpan, dan dispatch ke semua output."""
from __future__ import annotations

import asyncio
import logging
import math
import time
import uuid
from collections import deque
from typing import Callable

from ..location import stale_s
from ..state import HR_STALE_S

log = logging.getLogger(__name__)

SEVERITY = {
    "panic": 3,
    "weapon": 2, "hr_high": 2, "hr_low": 2, "camera_offline": 2, "band_offline": 2,
    "battery_critical": 2, "fault": 2,      # fault: bagian vest yang melindungi anak tidak bekerja
    "help_call": 2, "distress": 2,   # suara: "tolong" berulang / teriakan atau perkelahian + tanda bahaya lain
    "scream": 1, "listen": 1,        # suara: teriakan atau tangisan saja; catatan dengar langsung dipakai
    "fight": 1,                      # perkelahian orang lain di depan kamera (fight/monitor.py)
    "zone_enter": 1, "gps_lost": 1, "battery_low": 1, "child_battery": 1,
    "custom": 1,  # dicatat oleh aturan otomasi (blok "catat event"); tingkat bisa diatur per blok
}
SOUNDS = {
    "weapon": "weapon.wav", "hr_high": "hr.wav", "hr_low": "hr.wav",
    "zone_enter": "zone.wav", "camera_offline": "offline.wav", "band_offline": "offline.wav",
    "battery_low": "battery.wav", "battery_critical": "battery.wav",
}  # panic, help_call, distress: vest diam; sirenenya di HP orang tua. Bunyi di vest diatur lewat Otomasi
NO_TELEGRAM = {"gps_lost", "scream", "listen", "fight"}  # di web saja
SNAPSHOT_TYPES = {"panic", "weapon", "scream", "help_call", "distress", "fight"}  # foto diambil dari kamera
ALARM_TYPES = {"panic", "weapon", "hr_high", "hr_low", "help_call", "distress"}  # alarm aktif sampai ditandai ditangani


class EventEngine:
    def __init__(self, cfg, state, bus, db, snapshots, telegram, speaker,
                 frame_source: Callable[[], bytes | None]):
        self.cfg = cfg
        self.state = state
        self.bus = bus
        self.db = db
        self.snapshots = snapshots
        self.telegram = telegram
        self.speaker = speaker
        self.frame_source = frame_source
        self.automation = None  # AutomationRunner: bila aktif, menggantikan _default_actions
        self.emergency = None   # Emergency: tombol panic menyalakan panggilan suara
        self._last: dict[str, float] = {}
        self._tasks: set[asyncio.Task] = set()
        self._to_telegram: deque[str] = deque(maxlen=50)  # id event yang dikirim ke Telegram (rekaman ikut menyusul)

    # ---- pemicu dari thread lain ----
    def trigger_panic_threadsafe(self) -> None:
        """Dipanggil langsung dari thread tombol panic."""
        loop = self.bus.loop
        if loop and not loop.is_closed():
            data = {"source": "button"}
            loop.call_soon_threadsafe(self._spawn, self.emergency.press(self, data) if self.emergency else self.emit("panic", data))

    def on_detection_threadsafe(self, det: dict, jpeg: bytes) -> None:
        """Dipanggil thread vision saat deteksi lolos filter temporal."""
        loop = self.bus.loop
        if loop and not loop.is_closed():
            data = {"label": det["label"], "conf": det["conf"], "box": det["box"]}
            loop.call_soon_threadsafe(self._spawn, self.emit("weapon", data, snapshot=jpeg))

    def emit_threadsafe(self, type_: str, data: dict) -> None:
        loop = self.bus.loop
        if loop and not loop.is_closed():
            loop.call_soon_threadsafe(self._spawn, self.emit(type_, data))

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ---- lokasi ----
    def location(self) -> dict:
        gps = self.state.get("gps")
        fix_ts = gps.get("fix_ts")
        if fix_ts is None or gps.get("lat") is None:
            return {"lat": None, "lon": None, "loc_src": "none", "loc_age_s": None}
        age = time.time() - fix_ts
        src = (gps.get("src") or "gps") if age <= stale_s(self.cfg, gps.get("src")) else "last_known"
        return {"lat": gps["lat"], "lon": gps["lon"], "loc_src": src, "loc_age_s": int(age)}

    def sent_to_telegram(self, ev_id: str) -> bool:
        return ev_id in self._to_telegram

    def started_at(self, *types: str) -> float:
        """Kapan (monotonic) salah satu event ini terakhir diterima `emit`, juga bila belum selesai disimpan dan disebarkan."""
        return max(self._last.get(t, -math.inf) for t in types)

    # ---- inti ----
    async def emit(self, type_: str, data: dict | None = None, snapshot: bytes | None = None,
                   cooldown_key: str | None = None, force: bool = False, severity: int | None = None,
                   run_actions: bool = True, loc: dict | None = None) -> dict | None:
        """`loc` = lokasi khusus event ini (tombol darurat HP anak); default lokasi vest."""
        key = cooldown_key or type_
        cooldown = float(self.cfg.get(f"alerts.cooldown_s.{type_}", 60) or 0)
        now = time.monotonic()
        if not force and key in self._last and now - self._last[key] < cooldown:
            log.debug("event %s diredam cooldown", key)
            return None
        self._last[key] = now

        when = self.cfg.now()
        ev_id = uuid.uuid4().hex[:12]
        loc = loc or self.location()
        data = dict(data or {})
        hr = self.state.live_hr(float(self.cfg.get("heart_rate.stale_s", HR_STALE_S)))
        if hr and hr.get("finger") and hr.get("bpm"):
            data.setdefault("bpm", hr["bpm"])
        if loc["loc_age_s"] is not None:
            data["loc_age_s"] = loc["loc_age_s"]
        ev = {
            "id": ev_id, "ts": when.isoformat(timespec="seconds"), "type": type_,
            "severity": severity if severity is not None else SEVERITY.get(type_, 1), "data": data,
            "lat": loc["lat"], "lon": loc["lon"], "loc_src": loc["loc_src"],
            "snapshot": None, "audio": None, "video": None, "notified": False, "acknowledged": False,
        }
        if snapshot is None and type_ in SNAPSHOT_TYPES:
            snapshot = self.frame_source()
        if snapshot:
            try:
                # kartu SD macet tidak boleh menunda alarmnya
                ev["snapshot"] = await asyncio.wait_for(asyncio.to_thread(self.snapshots.save, snapshot, ev_id, when), 2)
            except Exception:
                log.exception("gagal menyimpan snapshot")
        log.warning("EVENT %s sev=%d %s", type_, ev["severity"], data)

        custom = run_actions and self.automation is not None and self.automation.active
        if run_actions and not custom:
            self._default_sound_alarm(ev)  # suara lebih dulu (paling cepat dirasakan pemakai)

        try:
            await self.db.insert_event(ev)
        except Exception:
            log.exception("gagal menyimpan event")
        self.bus.publish("event", ev)

        if custom:
            self.automation.on_event(ev)  # aturan kustom menggantikan aksi default
        elif run_actions:
            self._default_notify(ev)
        return ev

    # ---- aksi default (dipakai bila otomasi nonaktif; ditiru persis oleh automation.blocks.default_workspace) ----
    def _default_sound_alarm(self, ev: dict) -> None:
        sound = SOUNDS.get(ev["type"])
        if sound and self.speaker:
            self.speaker.play(sound, priority=ev["severity"])
        if ev["type"] in ALARM_TYPES:
            self.state.update("alarm", active=True, last_event=ev["id"])

    def _default_notify(self, ev: dict) -> None:
        if ev["type"] not in NO_TELEGRAM and self.telegram and self.telegram.enabled:
            self._spawn(self._notify(ev))

    async def _notify(self, ev: dict) -> None:
        self._to_telegram.append(ev["id"])
        if await self.telegram.notify(ev):
            ev["notified"] = True
            await self.db.mark_notified(ev["id"])
            self.bus.publish("event_update", {"id": ev["id"], "notified": True})

    async def ack(self, ev_id: str) -> bool:
        ok = await self.db.ack_event(ev_id)
        await self.refresh_alarm()
        self.bus.publish("event_update", {"id": ev_id, "acknowledged": True})
        return ok

    async def ack_all(self, keep: str | None = None) -> int:
        """`keep` = panggilan darurat yang masih berjalan: hanya selesai lewat "Tandai aman" miliknya sendiri."""
        n, alarms = await self.db.ack_all(keep)
        await self.refresh_alarm()
        for ev_id in alarms if keep else ["*"]:     # "*" ikut mematikan sirene di HP orang tua
            self.bus.publish("event_update", {"id": ev_id, "acknowledged": True})
        return n

    async def refresh_alarm(self) -> None:
        active = await self.db.unacked_alarms() > 0
        self.state.update("alarm", active=active)

    async def final_message(self, text: str) -> None:
        """Pesan terakhir sebelum shutdown (langsung, tanpa antre)."""
        if self.speaker:
            self.speaker.play("battery.wav", priority=2)
        if self.telegram and self.telegram.enabled:
            try:
                await asyncio.wait_for(self.telegram.send_text(text), 15)
            except Exception as e:
                log.warning("pesan terakhir gagal: %s", e)

    async def flush(self) -> None:
        if self._tasks:
            await asyncio.wait(list(self._tasks), timeout=10)
        await self.db.close()
