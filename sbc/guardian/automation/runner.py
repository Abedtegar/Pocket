"""Menjalankan aturan otomasi (workspace Blockly) di atas EventEngine.

- Aturan `KETIKA event` dipanggil EventEngine.emit() lewat on_event() saat otomasi aktif
  (aksi default EventEngine tidak dijalankan).
- Aturan `KETIKA kondisi` dievaluasi tick() tiap detik: harus benar terus selama `SUSTAIN` detik,
  terpicu sekali saat mulai benar (aktif lagi setelah kondisi salah), dan dibatasi `COOLDOWN`.
- Batas per eksekusi: max_steps langkah dan max_wait_s total tunggu, agar aturan tidak bisa membuat hang.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from datetime import datetime

from ..engine.rules import SustainTracker
from ..outputs.telegram import TITLES
from ..state import HR_STALE_S
from . import blocks as B

log = logging.getLogger(__name__)
SETTING_KEY = "automation"


class StopRule(Exception):
    pass


class Exec:
    """Status satu eksekusi aturan."""

    def __init__(self, rule: B.Rule, ev: dict | None, max_steps: int, max_wait: float):
        self.rule = rule
        self.ev = ev
        self.steps = 0
        self.max_steps = max_steps
        self.wait_left = max_wait
        self.actions: list[str] = []

    def step(self) -> None:
        self.steps += 1
        if self.steps > self.max_steps:
            raise StopRule(f"melebihi {self.max_steps} langkah")


class AutomationRunner:
    def __init__(self, cfg, state, engine, speaker, telegram, library, db, zone_source=None):
        self.cfg = cfg
        self.state = state
        self.engine = engine
        self.speaker = speaker
        self.telegram = telegram
        self.library = library
        self.db = db
        self.zone_source = zone_source  # callable -> ZoneTracker | None
        self.enabled = False
        self.workspace: dict | None = None
        self.rules: list[B.Rule] = []
        self.warnings: list[str] = []
        self.errors: list[str] = []
        self.run_log: deque = deque(maxlen=50)
        self._cond: dict[str, dict] = {}
        self._tasks: set[asyncio.Task] = set()

    # ---------------- simpan / muat ----------------
    @property
    def active(self) -> bool:
        return self.enabled and not self.errors and self.workspace is not None

    @property
    def is_default(self) -> bool:
        return self.workspace is None

    def current_workspace(self) -> dict:
        return self.workspace if self.workspace is not None else B.default_workspace()

    def apply(self, enabled: bool, workspace: dict | None) -> tuple[list[str], list[str]]:
        workspace, notes = B.migrate(workspace)
        rules, warnings, errors = B.validate(workspace or B.default_workspace(), self.library.exists)
        warnings = notes + warnings
        if errors:
            return warnings, errors
        self.enabled = bool(enabled)
        self.workspace = workspace
        self.rules, self.warnings, self.errors = rules, warnings, []
        self._cond = {}
        return warnings, []

    async def load(self) -> None:
        saved = await self.db.get_setting(SETTING_KEY, None) or {}
        ws, notes = saved.get("workspace"), []
        if isinstance(ws, dict) and isinstance((ws.get("blocks") or {}).get("blocks"), list):
            ws, notes = B.add_new_events(ws, saved.get("events"))
        warnings, errors = self.apply(bool(saved.get("enabled")), ws)
        self.warnings = warnings = notes + warnings
        if errors:
            # workspace tersimpan rusak -> jangan diam-diam mematikan alarm: pakai default
            log.error("aturan otomasi tersimpan tidak valid (%s) -> sistem default", "; ".join(errors))
            self.enabled, self.errors = False, errors
        log.info("otomasi %s: %d aturan%s", "AKTIF" if self.active else "nonaktif (sistem default)",
                 len(self.rules), f", {len(warnings)} peringatan" if warnings else "")

    async def save(self, enabled: bool, workspace: dict | None) -> tuple[list[str], list[str]]:
        warnings, errors = self.apply(enabled, workspace)
        if errors:
            return warnings, errors
        await self.db.set_setting(SETTING_KEY, {"enabled": self.enabled, "workspace": self.workspace, "events": list(B.EVENT_LABELS),
                                                "updated": self.cfg.now_iso()})
        log.info("aturan otomasi disimpan: %s, %d aturan", "aktif" if self.enabled else "nonaktif", len(self.rules))
        return warnings, []

    def status(self) -> dict:
        last_err = next((r for r in reversed(self.run_log) if r.get("error")), None)
        return {"enabled": self.enabled, "active": self.active, "rules": len(self.rules),
                "warnings": self.warnings, "errors": self.errors, "last_error": last_err}

    # ---------------- pemicu ----------------
    def on_event(self, ev: dict) -> None:
        for r in self.rules:
            if r.kind == "event" and r.event == ev["type"]:
                self._spawn(r, ev)

    def on_start(self) -> None:
        if self.active:
            for r in self.rules:
                if r.kind == "start":
                    self._spawn(r, None)

    async def tick_loop(self) -> None:
        while True:
            try:
                if self.active:
                    self.tick(time.time())
            except Exception:
                log.exception("tick otomasi gagal")
            await asyncio.sleep(float(self.cfg.get("automation.tick_s", 1)))

    def tick(self, now: float) -> list[str]:
        fired = []
        for r in self.rules:
            if r.kind != "condition":
                continue
            st = self._cond.setdefault(r.id, {"sustain": SustainTracker(), "armed": True, "last": None})
            ex = Exec(r, None, int(self.cfg.get("automation.max_steps", 2000)), 0)
            try:
                cond = bool(self.eval(B.child(r.block, "COND"), ex))
            except Exception as e:
                self._log(r, None, [], f"kondisi gagal: {e}")
                continue
            if not cond:
                st["sustain"].since = None
                st["armed"] = True
                continue
            if not st["armed"]:
                continue
            if not st["sustain"].update(True, now, r.sustain_s):
                continue
            if st["last"] is not None and now - st["last"] < r.cooldown_s:
                continue
            st["armed"] = False
            st["last"] = now
            fired.append(r.id)
            self._spawn(r, None)
        return fired

    def _spawn(self, rule: B.Rule, ev: dict | None) -> None:
        task = asyncio.ensure_future(self.run_rule(rule, ev))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ---------------- eksekusi ----------------
    async def run_rule(self, rule: B.Rule, ev: dict | None) -> Exec:
        ex = Exec(rule, ev, int(self.cfg.get("automation.max_steps", 2000)),
                  float(self.cfg.get("automation.max_wait_s", 300)))
        err = None
        try:
            await asyncio.wait_for(self.run_chain(B.child(rule.block, "DO"), ex),
                                   ex.wait_left + 30)
        except StopRule as e:
            err = str(e)
        except asyncio.TimeoutError:
            err = "waktu eksekusi habis"
        except Exception as e:
            log.exception("aturan %s gagal", rule.label)
            err = f"{type(e).__name__}: {e}"
        self._log(rule, ev, ex.actions, err)
        return ex

    def _log(self, rule: B.Rule, ev: dict | None, actions: list[str], err: str | None) -> None:
        self.run_log.append({"ts": self.cfg.now_iso(), "rule": rule.label, "rule_id": rule.id,
                             "event": ev["type"] if ev else None, "actions": actions, "error": err})
        if err:
            log.warning("aturan '%s': %s", rule.label, err)

    async def run_chain(self, b: dict | None, ex: Exec) -> None:
        while isinstance(b, dict):
            ex.step()
            await self.run_stmt(b, ex)
            b = B.nxt(b)

    async def run_stmt(self, b: dict, ex: Exec) -> None:
        t = b.get("type")
        f = lambda name, d=None: B.fieldv(b, name, d)  # noqa: E731
        ev = ex.ev
        if t == "controls_if":
            extra = b.get("extraState") or {}
            n = 1 + int(extra.get("elseIfCount", 0) or 0)
            for i in range(n):
                if self.eval(B.child(b, f"IF{i}"), ex):
                    await self.run_chain(B.child(b, f"DO{i}"), ex)
                    return
            if B.child(b, "ELSE") is not None:
                await self.run_chain(B.child(b, "ELSE"), ex)
        elif t == "controls_repeat_ext":
            times = int(max(0, min(B.MAX_REPEAT, B.to_float(self.eval(B.child(b, "TIMES"), ex), 0))))
            for _ in range(times):
                await self.run_chain(B.child(b, "DO"), ex)
        elif t == "guardian_play_sound":
            sound, prio = str(f("SOUND", "")), int(B.to_float(f("PRIORITY"), 1))
            if self.speaker:
                self.speaker.play(sound, priority=prio)
            ex.actions.append(f"suara {sound}")
        elif t == "guardian_stop_sound":
            if self.speaker:
                self.speaker.stop_playback()
            ex.actions.append("hentikan suara")
        elif t == "guardian_set_alarm":
            self.state.update("alarm", active=True, last_event=ev["id"] if ev else None)
            ex.actions.append("alarm")
        elif t == "guardian_wait":
            secs = max(0.0, B.to_float(f("SECONDS"), 1))
            if secs > ex.wait_left:
                raise StopRule("total waktu tunggu melebihi batas")
            ex.wait_left -= secs
            await asyncio.sleep(secs)
            ex.actions.append(f"tunggu {secs:g}s")
        elif t == "guardian_notify_event":
            if ev is None:
                ex.actions.append("notifikasi event (dilewati: tidak ada event)")
            elif self.telegram and self.telegram.enabled:
                await self.engine._notify(ev)
                ex.actions.append("notifikasi event")
            else:
                ex.actions.append("notifikasi event (Telegram nonaktif)")
        elif t == "guardian_telegram_text":
            text = self.render(str(f("TEXT", "")), ev)
            await self._telegram("text", text, ex)
        elif t == "guardian_telegram_photo":
            await self._telegram("photo", self.render(str(f("TEXT", "")), ev), ex)
        elif t == "guardian_send_location":
            await self._telegram("location", "", ex)
        elif t == "guardian_record_event":
            title = self.render(str(f("TITLE", "Aturan kustom")), ev)[:200]
            level = int(max(1, min(3, B.to_float(f("LEVEL"), 1))))
            new = await self.engine.emit("custom", {"title": title, "rule": ex.rule.label},
                                         cooldown_key=f"custom:{title}", severity=level, run_actions=False)
            if new and ex.ev is None:
                ex.ev = new  # blok berikutnya (mis. notifikasi event) memakai event ini
            ex.actions.append(f"catat event '{title}'" + ("" if new else " (diredam cooldown)"))
        else:
            raise StopRule(f"blok aksi tidak dikenal: {t}")

    async def _telegram(self, kind: str, text: str, ex: Exec) -> None:
        tg = self.telegram
        if not (tg and tg.enabled):
            ex.actions.append(f"telegram {kind} (Telegram nonaktif)")
            return
        loc = self.engine.location()
        try:
            if kind == "text":
                await tg.send_text(text)
            elif kind == "photo":
                jpeg = self.engine.frame_source()
                if jpeg:
                    await tg.send_photo(jpeg, text)
                else:
                    await tg.send_text(text + "\n(kamera tidak tersedia)")
            elif kind == "location":
                if loc["lat"] is None:
                    await tg.send_text("📍 Lokasi tidak tersedia (GPS belum dapat fix)")
                else:
                    await tg.send_location(loc["lat"], loc["lon"])
            ex.actions.append(f"telegram {kind}")
        except Exception as e:
            if kind in ("text", "photo") and text:
                await self.db.outbox_add(self.cfg.now_iso(), {"text": text})
            ex.actions.append(f"telegram {kind} gagal → outbox")
            log.warning("telegram %s dari aturan gagal: %s", kind, e)

    # ---------------- nilai ----------------
    def eval(self, b: dict | None, ex: Exec):
        if b is None:
            return None
        ex.step()
        t = b.get("type")
        f = lambda name, d=None: B.fieldv(b, name, d)  # noqa: E731
        if t == "logic_boolean":
            return f("BOOL") == "TRUE"
        if t == "math_number":
            return B.to_float(f("NUM"), 0)
        if t == "text":
            return str(f("TEXT", ""))
        if t == "logic_negate":
            return not self.eval(B.child(b, "BOOL"), ex)
        if t == "logic_operation":
            a = bool(self.eval(B.child(b, "A"), ex))
            if f("OP") == "OR":
                return a or bool(self.eval(B.child(b, "B"), ex))
            return a and bool(self.eval(B.child(b, "B"), ex))
        if t == "logic_compare":
            return compare(f("OP"), self.eval(B.child(b, "A"), ex), self.eval(B.child(b, "B"), ex))
        if t == "guardian_sensor_number":
            return self.sensor_number(f("SENSOR"))
        if t == "guardian_sensor_bool":
            return self.sensor_bool(f("SENSOR"))
        if t == "guardian_in_zone":
            return self.in_zone(str(f("ZONE", "*")))
        if t == "guardian_time_between":
            now = self.cfg.now()
            return time_between(f("FROM"), f("TO"), now.hour * 60 + now.minute)
        if t == "guardian_event_number":
            return event_number(ex.ev, f("KEY"))
        if t == "guardian_event_text":
            return event_text(ex.ev, f("KEY"))
        raise StopRule(f"blok nilai tidak dikenal: {t}")

    def sensor_number(self, key: str):
        st = self.state
        if key == "bpm":
            hr = self._live_hr()
            return float(hr.get("bpm") or 0) if hr.get("finger") else 0.0
        if key == "battery_pct":
            return st.value("power", "pct")
        if key == "battery_v":
            return st.value("power", "voltage")
        if key == "band_batt_pct":
            return st.value("band", "batt_pct") if st.value("band", "online") else None
        if key == "band_rssi":
            return st.value("band", "rssi")
        if key == "gps_sats":
            return st.value("gps", "sats") or 0
        if key == "detect_conf":
            return self._best_detection() * 100
        if key == "hour":
            return float(self.cfg.now().hour)
        if key == "minute":
            return float(self.cfg.now().minute)
        raise StopRule(f"sensor tidak dikenal: {key}")

    def sensor_bool(self, key: str) -> bool:
        st = self.state
        if key == "finger":
            return bool(self._live_hr().get("finger"))
        if key in ("camera_online", "band_online"):
            return bool(st.value(key.split("_")[0], "online"))
        if key == "gps_fix":
            return bool(st.value("gps", "fix"))
        if key == "internet":
            return bool(st.value("net", "internet"))
        if key == "alarm_active":
            return bool(st.value("alarm", "active"))
        if key == "object_detected":
            return self._best_detection() > 0
        raise StopRule(f"sensor tidak dikenal: {key}")

    def _live_hr(self) -> dict:
        return self.state.live_hr(float(self.cfg.get("heart_rate.stale_s", HR_STALE_S))) or {}

    def _best_detection(self) -> float:
        targets = set(self.cfg.get("vision.classes", []) or [])
        dets = self.state.value("vision", "detections") or []
        return max((float(d.get("conf", 0)) for d in dets if not targets or d.get("label") in targets), default=0.0)

    def in_zone(self, zone: str) -> bool:
        tracker = self.zone_source() if self.zone_source else None
        if tracker is None:
            return False
        inside = tracker.inside()
        return bool(inside) if zone == "*" else any(str(z) == zone for z in inside)

    def render(self, template: str, ev: dict | None) -> str:
        """`{kunci}` diganti nilainya; kunci tak dikenal dan kurung kurawal lain dibiarkan apa adanya."""
        values = self.template_vars(ev)
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1], m[0])), template)

    def template_vars(self, ev: dict | None) -> dict:
        now = self.cfg.now()
        data = (ev or {}).get("data") or {}
        loc = self.engine.location()
        if ev and ev.get("lat") is not None:
            lat, lon = ev["lat"], ev["lon"]
        else:
            lat, lon = loc["lat"], loc["lon"]
        hr = self._live_hr()
        bpm = data.get("bpm") or (hr.get("bpm") if hr.get("finger") else None)
        pct = data.get("pct", self.state.value("power", "pct"))
        title = data.get("title") or (TITLES.get(ev["type"], ev["type"]) if ev else "")
        try:
            when = datetime.fromisoformat(ev["ts"]) if ev else now
        except (KeyError, ValueError, TypeError):
            when = now
        return {
            "waktu": when.strftime("%d-%m-%Y %H:%M:%S"), "jam": when.strftime("%H:%M"),
            "event": B.EVENT_LABELS.get(ev["type"], title) if ev else "", "judul": title,
            "objek": data.get("label", "-"),
            "akurasi": f"{float(data['conf']) * 100:.0f}%" if data.get("conf") is not None else "-",
            "zona": data.get("zone", "-"), "bpm": bpm if bpm else "-",
            "baterai": f"{pct}%" if pct is not None else "-",
            "lokasi": f"{lat:.5f}, {lon:.5f}" if lat is not None else "tidak tersedia",
            "maps": f"https://maps.google.com/?q={lat:.5f},{lon:.5f}" if lat is not None else "-",
        }

    async def flush(self) -> None:
        if self._tasks:
            await asyncio.wait(list(self._tasks), timeout=5)


# ---------------- fungsi murni (mudah diuji) ----------------
def compare(op: str, a, b) -> bool:
    if a is None or b is None:
        return op == "NEQ" and a != b
    if not (isinstance(a, str) or isinstance(b, str)):
        a, b = B.to_float(a), B.to_float(b)
    else:
        a, b = str(a).strip().lower(), str(b).strip().lower()
    try:
        return {"EQ": a == b, "NEQ": a != b, "LT": a < b, "LTE": a <= b, "GT": a > b, "GTE": a >= b}[op]
    except (KeyError, TypeError):
        return False


def _minutes(hhmm: str) -> int | None:
    m = B.TIME_RE.match(str(hhmm or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def time_between(start: str, end: str, now_min: int) -> bool:
    """Rentang [start, end); end < start berarti melewati tengah malam (mis. 18:00-05:00)."""
    s, e = _minutes(start), _minutes(end)
    if s is None or e is None:
        return False
    if s == e:
        return True
    if s < e:
        return s <= now_min < e
    return now_min >= s or now_min < e


def event_number(ev: dict | None, key: str):
    if not ev:
        return None
    data = ev.get("data") or {}
    if key == "conf_pct":
        return None if data.get("conf") is None else float(data["conf"]) * 100
    if key == "bpm":
        return data.get("bpm")
    if key == "battery_pct":
        return data.get("pct")
    return None


def event_text(ev: dict | None, key: str) -> str:
    if not ev:
        return ""
    data = ev.get("data") or {}
    if key == "label":
        return str(data.get("label", ""))
    if key == "zone":
        return str(data.get("zone", ""))
    if key == "type":
        return str(ev.get("type", ""))
    return ""
