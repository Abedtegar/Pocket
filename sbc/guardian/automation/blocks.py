"""Katalog blok otomasi (Blockly), template default, dan validasi workspace.

Workspace = JSON dari `Blockly.serialization.workspaces.save()` di web. Server TIDAK menjalankan kode
hasil generator Blockly; workspace diinterpretasi oleh `runner.py` dengan whitelist tipe blok di bawah.
Definisi tampilan blok ada di `web/automation.js`; nama tipe, field, dan input harus sama dengan di sini.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

from ..engine.event_engine import ALARM_TYPES, NO_TELEGRAM, SEVERITY, SOUNDS

EVENT_LABELS = {
    "panic": "Tombol panic ditekan", "weapon": "Senjata tajam terdeteksi", "hr_high": "Detak jantung tinggi",
    "hr_low": "Detak jantung rendah", "zone_enter": "Masuk zona rawan", "camera_offline": "Kamera terputus",
    "band_offline": "Band terputus",
    "gps_lost": "GPS hilang", "battery_low": "Baterai rendah", "battery_critical": "Baterai kritis",
    "scream": "Teriakan atau tangisan terdengar", "help_call": "Teriakan minta tolong",
    "distress": "Teriakan atau perkelahian + tanda bahaya lain", "listen": "Dengar langsung dipakai",
    "fight": "Perkelahian terlihat di kamera",
    "fault": "Bagian vest tidak bekerja", "child_battery": "Baterai HP anak hampir habis",
}
SENSOR_NUMBERS = {
    "bpm": "detak jantung (bpm)", "battery_pct": "baterai vest (%)", "battery_v": "baterai vest (V)",
    "band_batt_pct": "baterai band (%)", "band_rssi": "sinyal band (dBm)", "gps_sats": "jumlah satelit GPS",
    "detect_conf": "akurasi deteksi senjata saat ini (%)", "hour": "jam sekarang (0-23)", "minute": "menit sekarang",
}
SENSOR_BOOLS = {
    "finger": "sensor detak menempel", "camera_online": "kamera online", "band_online": "band online",
    "gps_fix": "GPS dapat lokasi",
    "internet": "internet tersedia", "alarm_active": "alarm sedang aktif", "object_detected": "senjata terlihat di kamera",
}
EVENT_NUMBERS = {"conf_pct": "akurasi deteksi (%)", "bpm": "detak jantung (bpm)", "battery_pct": "baterai (%)"}
EVENT_TEXTS = {"label": "nama objek", "zone": "nama zona", "type": "jenis event"}
PRIORITIES = {"1": "rendah", "2": "tinggi", "3": "darurat"}
TEMPLATE_KEYS = ["waktu", "jam", "event", "judul", "objek", "akurasi", "zona", "bpm", "baterai", "lokasi", "maps"]

HATS = {"guardian_when_event", "guardian_when_condition", "guardian_when_start"}
VALUE_BLOCKS = {
    "guardian_sensor_number", "guardian_sensor_bool", "guardian_in_zone", "guardian_time_between",
    "guardian_event_number", "guardian_event_text",
    "logic_compare", "logic_operation", "logic_negate", "logic_boolean", "math_number", "text",
}
STATEMENT_BLOCKS = {
    "guardian_play_sound", "guardian_stop_sound", "guardian_notify_event", "guardian_telegram_text",
    "guardian_telegram_photo", "guardian_send_location", "guardian_set_alarm",
    "guardian_wait", "guardian_record_event", "controls_if", "controls_repeat_ext",
}
KNOWN = HATS | VALUE_BLOCKS | STATEMENT_BLOCKS
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
MAX_BLOCKS = 500
MAX_DEPTH = 30
MAX_REPEAT = 20


@dataclass
class Rule:
    id: str
    kind: str            # event | condition | start
    block: dict          # blok hat (mentah)
    event: str | None = None
    sustain_s: float = 0.0
    cooldown_s: float = 0.0
    label: str = ""
    extra: dict = field(default_factory=dict)


def catalog(sounds: list[dict] | None = None, zones: list[dict] | None = None) -> dict:
    return {
        "events": EVENT_LABELS, "sensor_numbers": SENSOR_NUMBERS, "sensor_bools": SENSOR_BOOLS,
        "event_numbers": EVENT_NUMBERS, "event_texts": EVENT_TEXTS, "priorities": PRIORITIES,
        "template_keys": TEMPLATE_KEYS,
        "sounds": [{"id": s["id"], "label": s["label"]} for s in (sounds or [])],
        "zones": [{"id": str(z["id"]), "name": z["name"]} for z in (zones or [])],
    }


# ---------------- template default ----------------
def _chain(blocks: list[dict]) -> dict | None:
    """Rangkai daftar blok statement lewat `next`."""
    head = None
    for b in reversed(blocks):
        if head is not None:
            b = {**b, "next": {"block": head}}
        head = b
    return head


def _default_rule(ev: str, x: int, y: int) -> dict | None:
    body = []
    if ev in SOUNDS:
        body.append({"type": "guardian_play_sound", "id": f"d_{ev}_snd",
                     "fields": {"SOUND": SOUNDS[ev], "PRIORITY": str(SEVERITY.get(ev, 1))}})
    if ev in ALARM_TYPES:
        body.append({"type": "guardian_set_alarm", "id": f"d_{ev}_alarm"})
    if ev not in NO_TELEGRAM:
        body.append({"type": "guardian_notify_event", "id": f"d_{ev}_tg"})
    if not body:
        return None  # default tidak melakukan apa pun untuk event ini (mis. gps_lost: hanya di web)
    return {"type": "guardian_when_event", "id": f"d_{ev}", "x": x, "y": y,
            "fields": {"EVENT": ev}, "inputs": {"DO": {"block": _chain(body)}}}


def _height(rule: dict) -> int:
    """Tinggi aturan bawaan di editor (Blockly zelos) ditambah jarak ke aturan berikutnya."""
    n, b = 0, rule["inputs"]["DO"]["block"]
    while b:
        n, b = n + 1, b.get("next", {}).get("block")
    return 88 + 56 * n + 24


def default_workspace() -> dict:
    """Workspace yang meniru persis aksi default EventEngine (_default_actions)."""
    tops: list[dict] = []
    y = 20
    for ev in EVENT_LABELS:
        rule = _default_rule(ev, 20, y)
        if rule:
            tops.append(rule)
            y += _height(rule)
    return {"blocks": {"languageVersion": 0, "blocks": tops}}


# event yang belum ada saat aturan disimpan oleh versi sebelum kunci "events" ikut disimpan
ADDED_LATER = ("scream", "help_call", "distress", "listen", "fault", "child_battery", "fight")


def add_new_events(ws: dict, known: list[str] | None) -> tuple[dict, list[str]]:
    """Aturan tersimpan menggantikan aksi default, jadi event yang lahir sesudahnya tidak akan berbunyi atau
    mengirim Telegram. Tambahkan aturan bawaannya sekali; `known` = event yang sudah ada saat aturan disimpan."""
    known = [e for e in EVENT_LABELS if e not in ADDED_LATER] if known is None else known
    tops = ws["blocks"]["blocks"]
    used = {fieldv(t, "EVENT") for t in tops if isinstance(t, dict)}
    added, y = [], 20
    for e in EVENT_LABELS:
        if e not in known and e not in used and (r := _default_rule(e, 860, y)):
            added.append(r)
            y += _height(r)
    if not added:
        return ws, []
    return ({**ws, "blocks": {**ws["blocks"], "blocks": tops + added}},
            [f"aturan bawaan ditambahkan untuk event baru: {EVENT_LABELS[fieldv(r, 'EVENT')]}" for r in added])


# ---------------- aturan dari sebelum smart vest ----------------
OLD_SENSORS = {"glasses_online": "camera_online", "rssi": "band_rssi", "glasses_batt_v": "band_batt_pct"}


def migrate(ws: dict | None) -> tuple[dict | None, list[str]]:
    """Sesuaikan workspace era kacamata: (workspace baru, catatan untuk pengguna). Input tidak diubah.

    Event `glasses_offline` menjadi `camera_offline` + salinannya untuk `band_offline`, karena dulu kacamata
    membawa kamera dan sensor detak sekaligus. Blok LED dibuang, blok di bawahnya tetap tersambung.
    """
    tops = ((ws or {}).get("blocks") or {}).get("blocks") if isinstance(ws, dict) else None
    if not isinstance(tops, list):
        return ws, []
    ws = copy.deepcopy(ws)
    tops = ws["blocks"]["blocks"]
    notes: list[str] = []

    def note(text: str) -> None:
        if text not in notes:
            notes.append(text)

    def fix(b):
        while isinstance(b, dict) and b.get("type") == "guardian_led":
            note("blok LED dihapus karena vest tidak memakai LED")
            b = nxt(b)
        if not isinstance(b, dict):
            return None
        f = b.get("fields") or {}
        if str(f.get("SENSOR")) in OLD_SENSORS:
            if f["SENSOR"] == "glasses_batt_v":
                note("sensor 'baterai kacamata (V)' diganti 'baterai band (%)': periksa angka pembandingnya")
            elif f["SENSOR"] == "rssi":
                note("sensor 'sinyal Wi-Fi kacamata' diganti 'sinyal band': periksa angka pembandingnya")
            f["SENSOR"] = OLD_SENSORS[f["SENSOR"]]
        inputs = b.get("inputs")
        for name, inp in list(inputs.items()) if isinstance(inputs, dict) else []:
            if isinstance(inp, dict) and isinstance(inp.get("block"), dict):
                inp["block"] = fix(inp["block"])
                if inp["block"] is None:
                    del inp["block"]
                    if not inp:
                        del inputs[name]
        if isinstance(b.get("next"), dict):
            follow = fix(b["next"].get("block"))
            if follow is None:
                del b["next"]
            else:
                b["next"]["block"] = follow
        return b

    def rename_ids(b, suffix: str) -> None:
        for v in b.values() if isinstance(b, dict) else []:
            rename_ids(v, suffix)
        if isinstance(b, dict) and isinstance(b.get("id"), str):
            b["id"] += suffix

    out = []
    for top in tops:
        top = fix(top) if isinstance(top, dict) else top
        if top is None:
            continue
        out.append(top)
        if isinstance(top, dict) and top.get("type") == "guardian_when_event" and fieldv(top, "EVENT") == "glasses_offline":
            top["fields"]["EVENT"] = "camera_offline"
            twin = copy.deepcopy(top)
            twin["fields"]["EVENT"] = "band_offline"
            twin["x"] = to_float(twin.get("x"), 20) + 420
            rename_ids(twin, "_band")
            out.append(twin)
            note("aturan 'Kacamata terputus' menjadi dua aturan: 'Kamera terputus' dan 'Band terputus'")
    ws["blocks"]["blocks"] = out
    return ws, notes


# ---------------- validasi ----------------
def child(block: dict, name: str) -> dict | None:
    inp = (block.get("inputs") or {}).get(name)
    if not isinstance(inp, dict):
        return None
    return inp.get("block") or inp.get("shadow")


def nxt(block: dict) -> dict | None:
    n = block.get("next")
    return n.get("block") if isinstance(n, dict) else None


def fieldv(block: dict, name: str, default=None):
    return (block.get("fields") or {}).get(name, default)


def to_float(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def validate(ws: dict, sound_exists=None) -> tuple[list[Rule], list[str], list[str]]:
    """Return (aturan, peringatan, error). Error -> workspace ditolak."""
    errors: list[str] = []
    warnings: list[str] = []
    rules: list[Rule] = []
    if not isinstance(ws, dict):
        return [], [], ["workspace tidak valid"]
    tops = ((ws.get("blocks") or {}).get("blocks")) or []
    if not isinstance(tops, list):
        return [], [], ["workspace tidak valid"]
    count = 0
    sounds_used: set[str] = set()

    def walk(b: dict, depth: int, where: str, in_event: bool, chain: bool = True):
        nonlocal count
        while isinstance(b, dict):
            count += 1
            if count > MAX_BLOCKS:
                errors.append(f"terlalu banyak blok (maks {MAX_BLOCKS})")
                return
            if depth > MAX_DEPTH:
                errors.append(f"susunan blok terlalu dalam (maks {MAX_DEPTH})")
                return
            t = b.get("type")
            if t not in KNOWN:
                errors.append(f"blok tidak dikenal: {t}")
            elif t in HATS:
                errors.append(f"blok pemicu tidak boleh berada di dalam aturan lain ({where})")
            elif t == "guardian_play_sound":
                sounds_used.add(str(fieldv(b, "SOUND", "")))
            elif t == "guardian_time_between":
                for f in ("FROM", "TO"):
                    if not TIME_RE.match(str(fieldv(b, f, ""))):
                        errors.append(f"jam tidak valid '{fieldv(b, f)}' di {where} (format HH:MM)")
            elif t in ("guardian_event_number", "guardian_event_text") and not in_event:
                warnings.append(f"{where}: data event dipakai di aturan tanpa event (nilainya kosong)")
            elif t == "guardian_notify_event" and not in_event:
                warnings.append(f"{where}: 'kirim notifikasi event' butuh event; tambahkan 'catat event' sebelumnya")
            for inp in (b.get("inputs") or {}).values():
                if isinstance(inp, dict):
                    sub = inp.get("block") or inp.get("shadow")
                    if sub:
                        walk(sub, depth + 1, where, in_event)
            if not chain:
                return
            b = nxt(b)

    for i, top in enumerate(tops):
        if not isinstance(top, dict):
            continue
        t = top.get("type")
        if t not in HATS:
            if t in KNOWN:
                warnings.append(f"blok '{t}' tidak tersambung ke pemicu KETIKA (diabaikan)")
                walk(top, 0, "blok lepas", False)
            else:
                errors.append(f"blok tidak dikenal: {t}")
            continue
        rid = str(top.get("id") or f"r{i}")
        if t == "guardian_when_event":
            ev = fieldv(top, "EVENT")
            if ev not in EVENT_LABELS:
                errors.append(f"event tidak dikenal: {ev}")
                continue
            rule = Rule(rid, "event", top, event=ev, label=f"KETIKA {EVENT_LABELS[ev]}")
        elif t == "guardian_when_condition":
            if child(top, "COND") is None:
                errors.append("blok 'KETIKA kondisi' belum diisi kondisinya")
                continue
            rule = Rule(rid, "condition", top, sustain_s=max(0.0, to_float(fieldv(top, "SUSTAIN"), 0)),
                        cooldown_s=max(0.0, to_float(fieldv(top, "COOLDOWN"), 60)), label="KETIKA kondisi")
            walk(child(top, "COND"), 1, rule.label, False, chain=False)
        else:
            rule = Rule(rid, "start", top, label="KETIKA sistem menyala")
        body = child(top, "DO")
        if body is None:
            warnings.append(f"{rule.label}: belum ada aksi")
        else:
            walk(body, 1, rule.label, rule.kind == "event")
        rules.append(rule)

    panic_tg = False
    for r in rules:
        if r.kind == "event" and r.event == "panic" and _contains(child(r.block, "DO"), {
                "guardian_notify_event", "guardian_telegram_text", "guardian_telegram_photo"}):
            panic_tg = True
    if not panic_tg:
        warnings.append("PERHATIAN: tombol panic tidak mengirim Telegram apa pun")
    if sound_exists is not None:
        for s in sorted(sounds_used):
            if not sound_exists(s):
                warnings.append(f"suara '{s}' tidak ada di pustaka")
    return rules, sorted(set(warnings), key=warnings.index), errors


def _contains(b: dict | None, types: set[str]) -> bool:
    while isinstance(b, dict):
        if b.get("type") in types:
            return True
        for inp in (b.get("inputs") or {}).values():
            if isinstance(inp, dict) and _contains(inp.get("block"), types):
                return True
        b = nxt(b)
    return False


def sounds_in(ws: dict) -> set[str]:
    out: set[str] = set()

    def walk(b):
        while isinstance(b, dict):
            if b.get("type") == "guardian_play_sound":
                out.add(str(fieldv(b, "SOUND", "")))
            for inp in (b.get("inputs") or {}).values():
                if isinstance(inp, dict):
                    walk(inp.get("block"))
            b = nxt(b)
    for top in ((ws or {}).get("blocks") or {}).get("blocks") or []:
        walk(top)
    return out
