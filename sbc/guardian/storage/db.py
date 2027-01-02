"""Akses SQLite (aiosqlite) sesuai skema plan.md 6.5."""
from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import aiosqlite

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY, ts TEXT NOT NULL, type TEXT NOT NULL,
  severity INTEGER NOT NULL, data TEXT, lat REAL, lon REAL,
  loc_src TEXT, snapshot TEXT, notified INTEGER DEFAULT 0,
  acknowledged INTEGER DEFAULT 0, audio TEXT, video TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS hr_samples (ts TEXT, bpm INTEGER, finger INTEGER);
CREATE INDEX IF NOT EXISTS idx_hr_ts ON hr_samples(ts);
CREATE TABLE IF NOT EXISTS gps_track (ts TEXT, lat REAL, lon REAL, sats INTEGER, hdop REAL, src TEXT, acc_m REAL);
CREATE INDEX IF NOT EXISTS idx_gps_ts ON gps_track(ts);
CREATE TABLE IF NOT EXISTS power_samples (ts TEXT, voltage REAL, current_a REAL, power_w REAL, pct INTEGER);
CREATE INDEX IF NOT EXISTS idx_power_ts ON power_samples(ts);
CREATE TABLE IF NOT EXISTS zones (
  id INTEGER PRIMARY KEY, name TEXT, lat REAL, lon REAL,
  radius_m REAL, active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS camera_presets (
  name TEXT PRIMARY KEY,
  sensor TEXT NOT NULL,
  preprocess TEXT NOT NULL,
  updated TEXT
);
CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY, created TEXT, payload TEXT, tries INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS push_subs (
  endpoint TEXT PRIMARY KEY, p256dh TEXT NOT NULL, auth TEXT NOT NULL, ua TEXT, created TEXT, device TEXT
);
"""

# kolom yang ditambahkan setelah database di lapangan dibuat: (tabel, kolom, tipe)
NEW_COLUMNS = (("events", "audio", "TEXT"), ("events", "video", "TEXT"), ("gps_track", "src", "TEXT"),
               ("gps_track", "acc_m", "REAL"), ("push_subs", "device", "TEXT"))

ALARM_TYPES = ("panic", "weapon", "hr_high", "hr_low", "help_call", "distress")


def _event_row(row: aiosqlite.Row) -> dict:
    d = dict(row)
    d["data"] = json.loads(d["data"]) if d.get("data") else {}
    d["notified"] = bool(d.get("notified"))
    d["acknowledged"] = bool(d.get("acknowledged"))
    return d


class Database:
    def __init__(self, path: Path, tz):
        self.path = path
        self.tz = tz
        self.conn: aiosqlite.Connection | None = None
        self.replaced: Path | None = None       # database lama yang rusak dan disisihkan saat start

    async def init(self) -> None:
        """Database rusak (daya putus saat menulis) tidak boleh membuat vest mati: disisihkan, lalu dibuat baru."""
        try:
            await self._open()
        except sqlite3.DatabaseError as e:
            await self.close()
            if isinstance(e, sqlite3.OperationalError):     # terkunci, disk penuh, izin: isinya tidak rusak
                raise
            self.replaced = self.path.with_name(f"{self.path.name}.rusak-{self._now():%Y%m%d-%H%M%S}")
            log.error("database rusak (%s), disisihkan ke %s", e, self.replaced.name)
            for end in ("", "-wal", "-shm"):
                f = Path(f"{self.path}{end}")
                if f.exists():
                    f.rename(f"{self.replaced}{end}")
            await self._open()
            await self._salvage(self.replaced)

    def _now(self) -> datetime:
        return datetime.now(self.tz)

    async def _salvage(self, old: Path) -> None:
        """Perangkat, pengaturan, zona, dan langganan notifikasi dari database rusak, sejauh masih terbaca."""
        for table in ("settings", "zones", "push_subs"):
            n = 0
            try:
                with contextlib.closing(sqlite3.connect(old)) as src:
                    for row in src.execute(f"SELECT * FROM {table}"):
                        await self.conn.execute(f"INSERT OR REPLACE INTO {table} VALUES ({','.join('?' * len(row))})", row)
                        n += 1
            except sqlite3.Error as e:
                log.warning("tabel %s hanya terbaca sebagian: %s", table, e)
            log.warning("diselamatkan dari database lama: %s %d baris", table, n)
        await self.conn.commit()

    async def _open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self.conn.execute("PRAGMA synchronous=NORMAL")
        async with self.conn.execute("PRAGMA quick_check(1)") as cur:
            if (why := (await cur.fetchone())[0]) != "ok":
                raise sqlite3.DatabaseError(why)
        await self.conn.executescript(SCHEMA)
        for table, col, type_ in NEW_COLUMNS:
            async with self.conn.execute(f"PRAGMA table_info({table})") as cur:
                if col not in [r["name"] for r in await cur.fetchall()]:
                    await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {type_}")
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn:
            conn, self.conn = self.conn, None
            try:
                await conn.commit()
            finally:
                await conn.close()

    def _since(self, minutes: float) -> str:
        return (datetime.now(self.tz) - timedelta(minutes=minutes)).isoformat(timespec="seconds")

    async def _all(self, sql: str, args: tuple = ()) -> list[dict]:
        async with self.conn.execute(sql, args) as cur:
            return [dict(r) for r in await cur.fetchall()]

    # ---- events ----
    async def insert_event(self, ev: dict) -> None:
        """Mengisi `ev["seq"]`, nomor urut yang terus naik. Jam vest bisa mundur setelah mati listrik, nomor ini tidak."""
        cur = await self.conn.execute(
            "INSERT INTO events (id, ts, type, severity, data, lat, lon, loc_src, snapshot, notified, acknowledged)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,0)",
            (ev["id"], ev["ts"], ev["type"], ev["severity"], json.dumps(ev.get("data") or {}),
             ev.get("lat"), ev.get("lon"), ev.get("loc_src"), ev.get("snapshot"), int(ev.get("notified", False))))
        ev["seq"] = cur.lastrowid
        await self.conn.commit()

    async def list_events(self, limit: int = 100, type_: str | None = None, offset: int = 0) -> list[dict]:
        sql = "SELECT rowid AS seq, * FROM events"
        args: list[Any] = []
        if type_:
            sql += " WHERE type = ?"
            args.append(type_)
        sql += " ORDER BY rowid DESC LIMIT ? OFFSET ?"
        args += [limit, offset]
        async with self.conn.execute(sql, args) as cur:
            return [_event_row(r) for r in await cur.fetchall()]

    async def last_seq(self) -> int:
        async with self.conn.execute("SELECT COALESCE(MAX(rowid), 0) FROM events") as cur:
            return (await cur.fetchone())[0]

    async def missed_events(self, after: int, min_severity: int = 2, limit: int = 20) -> list[dict]:
        """Alarm sesudah nomor urut `after` yang belum ditangani, terlama lebih dulu."""
        if after > await self.last_seq():       # database vest dibuat baru: semua isinya belum pernah dilihat HP
            after = 0
        sql = ("SELECT * FROM (SELECT rowid AS seq, * FROM events WHERE rowid > ? AND severity >= ? AND acknowledged = 0"
               " ORDER BY rowid DESC LIMIT ?) ORDER BY seq")
        async with self.conn.execute(sql, (after, min_severity, limit)) as cur:
            return [_event_row(r) for r in await cur.fetchall()]

    async def get_event(self, ev_id: str) -> dict | None:
        async with self.conn.execute("SELECT * FROM events WHERE id = ?", (ev_id,)) as cur:
            row = await cur.fetchone()
        return _event_row(row) if row else None

    async def ack_event(self, ev_id: str) -> bool:
        cur = await self.conn.execute("UPDATE events SET acknowledged = 1 WHERE id = ?", (ev_id,))
        await self.conn.commit()
        return cur.rowcount > 0

    async def ack_all(self, keep: str | None = None, min_severity: int = 2, limit: int = 50) -> tuple[int, list[str]]:
        """(jumlah yang baru ditandai, id alarm terbaru di antaranya); `keep` tidak disentuh."""
        rest = "WHERE acknowledged = 0 AND id IS NOT ?"
        async with self.conn.execute(f"SELECT id FROM events {rest} AND severity >= ? ORDER BY rowid DESC LIMIT ?",
                                     (keep, min_severity, limit)) as cur:
            alarms = [r[0] for r in await cur.fetchall()]
        cur = await self.conn.execute(f"UPDATE events SET acknowledged = 1 {rest}", (keep,))
        await self.conn.commit()
        return cur.rowcount, alarms

    async def mark_notified(self, ev_id: str) -> None:
        await self.conn.execute("UPDATE events SET notified = 1 WHERE id = ?", (ev_id,))
        await self.conn.commit()

    async def set_event_audio(self, ev_id: str, rel: str) -> None:
        await self.conn.execute("UPDATE events SET audio = ? WHERE id = ?", (rel, ev_id))
        await self.conn.commit()

    async def set_event_video(self, ev_id: str, rel: str) -> None:
        await self.conn.execute("UPDATE events SET video = ? WHERE id = ?", (rel, ev_id))
        await self.conn.commit()

    async def get_event(self, ev_id: str) -> dict | None:
        async with self.conn.execute("SELECT * FROM events WHERE id = ?", (ev_id,)) as cur:
            row = await cur.fetchone()
        return _event_row(row) if row else None

    async def last_event(self, types: tuple[str, ...]) -> dict | None:
        """Event terakhir menurut urutan tersimpan (bukan jam, yang bisa mundur setelah mati listrik)."""
        q = ",".join("?" * len(types))
        async with self.conn.execute(f"SELECT * FROM events WHERE type IN ({q}) ORDER BY rowid DESC LIMIT 1", types) as cur:
            row = await cur.fetchone()
        return _event_row(row) if row else None

    async def merge_event_data(self, ev_id: str, extra: dict) -> None:
        await self.conn.execute("UPDATE events SET data = json_patch(COALESCE(data, '{}'), ?) WHERE id = ?", (json.dumps(extra), ev_id))
        await self.conn.commit()

    async def unanswered_events(self, since: str) -> list[dict]:
        """Panggilan darurat yang rekamannya belum pernah dijawab siapa pun."""
        async with self.conn.execute("SELECT * FROM events WHERE ts >= ? AND audio IS NOT NULL AND json_extract(data, '$.unanswered') "
                                     "ORDER BY ts", (since,)) as cur:
            return [_event_row(r) for r in await cur.fetchall()]

    async def unacked_alarms(self, hours: float = 24) -> int:
        q = ",".join("?" * len(ALARM_TYPES))
        async with self.conn.execute(
                f"SELECT COUNT(*) FROM events WHERE acknowledged = 0 AND type IN ({q}) AND ts >= ?",
                (*ALARM_TYPES, self._since(hours * 60))) as cur:
            return (await cur.fetchone())[0]

    # ---- sampel ----
    async def add_hr(self, ts: str, bpm: int, finger: bool) -> None:
        await self.conn.execute("INSERT INTO hr_samples VALUES (?,?,?)", (ts, int(bpm), int(finger)))
        await self.conn.commit()

    async def hr_since(self, minutes: float) -> list[dict]:
        return await self._all("SELECT ts, bpm, finger FROM hr_samples WHERE ts >= ? ORDER BY ts",
                               (self._since(minutes),))

    async def add_gps(self, ts: str, lat: float, lon: float, sats: int, hdop: float | None,
                      src: str = "gps", acc_m: float | None = None) -> None:
        await self.conn.execute("INSERT INTO gps_track (ts, lat, lon, sats, hdop, src, acc_m) VALUES (?,?,?,?,?,?,?)",
                                (ts, lat, lon, sats, hdop, src, acc_m))
        await self.conn.commit()

    async def track_since(self, minutes: float) -> list[dict]:
        return await self._all("SELECT ts, lat, lon, sats, hdop, src, acc_m FROM gps_track WHERE ts >= ? ORDER BY ts",
                               (self._since(minutes),))

    async def add_power(self, ts: str, v: float, a: float, w: float, pct: int | None) -> None:
        await self.conn.execute("INSERT INTO power_samples VALUES (?,?,?,?,?)", (ts, v, a, w, pct))
        await self.conn.commit()

    async def power_since(self, minutes: float) -> list[dict]:
        return await self._all(
            "SELECT ts, voltage, current_a, power_w, pct FROM power_samples WHERE ts >= ? ORDER BY ts",
            (self._since(minutes),))

    async def purge_samples(self, days: int) -> None:
        cutoff = self._since(days * 24 * 60)
        for table in ("hr_samples", "gps_track", "power_samples"):
            await self.conn.execute(f"DELETE FROM {table} WHERE ts < ?", (cutoff,))
        await self.conn.commit()

    # ---- zona ----
    async def list_zones(self) -> list[dict]:
        rows = await self._all("SELECT * FROM zones ORDER BY id")
        for r in rows:
            r["active"] = bool(r["active"])
        return rows

    async def add_zone(self, name: str, lat: float, lon: float, radius_m: float, active: bool = True) -> int:
        cur = await self.conn.execute("INSERT INTO zones (name, lat, lon, radius_m, active) VALUES (?,?,?,?,?)",
                                      (name, lat, lon, radius_m, int(active)))
        await self.conn.commit()
        return cur.lastrowid

    async def update_zone(self, zone_id: int, fields: dict) -> bool:
        allowed = {k: v for k, v in fields.items() if k in ("name", "lat", "lon", "radius_m", "active")}
        if not allowed:
            return False
        if "active" in allowed:
            allowed["active"] = int(bool(allowed["active"]))
        sets = ", ".join(f"{k} = ?" for k in allowed)
        cur = await self.conn.execute(f"UPDATE zones SET {sets} WHERE id = ?", (*allowed.values(), zone_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def delete_zone(self, zone_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM zones WHERE id = ?", (zone_id,))
        await self.conn.commit()
        return cur.rowcount > 0

    # ---- settings ----
    async def get_setting(self, key: str, default: Any = None) -> Any:
        async with self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return json.loads(row[0]) if row else default

    async def set_setting(self, key: str, value: Any) -> None:
        await self.conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                                (key, json.dumps(value)))
        await self.conn.commit()

    # ---- langganan Web Push (notifikasi HP) ----
    async def push_sub_upsert(self, endpoint: str, p256dh: str, auth: str, ua: str, created: str, device: str | None = None) -> None:
        await self.conn.execute(
            "INSERT INTO push_subs (endpoint, p256dh, auth, ua, created, device) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(endpoint) DO UPDATE SET p256dh = excluded.p256dh, auth = excluded.auth, ua = excluded.ua, "
            "device = excluded.device", (endpoint, p256dh, auth, ua, created, device))
        await self.conn.commit()

    async def push_sub_list(self) -> list[dict]:
        return await self._all("SELECT endpoint, p256dh, auth, ua, created FROM push_subs ORDER BY created")

    async def push_sub_delete(self, endpoint: str) -> bool:
        cur = await self.conn.execute("DELETE FROM push_subs WHERE endpoint = ?", (endpoint,))
        await self.conn.commit()
        return cur.rowcount > 0

    async def push_sub_delete_device(self, device: str | None) -> None:
        """Langganan milik satu perangkat; None = langganan lama yang belum terikat perangkat mana pun."""
        await self.conn.execute("DELETE FROM push_subs WHERE device IS ?", (device,))
        await self.conn.commit()

    async def push_sub_count_old(self) -> int:
        return (await self._all("SELECT COUNT(*) AS n FROM push_subs WHERE device IS NULL"))[0]["n"]

    # ---- preset kamera ----
    async def list_presets(self) -> list[dict]:
        rows = await self._all("SELECT * FROM camera_presets ORDER BY name")
        for r in rows:
            r["sensor"] = json.loads(r["sensor"])
            r["preprocess"] = json.loads(r["preprocess"])
        return rows

    async def get_preset(self, name: str) -> dict | None:
        async with self.conn.execute("SELECT * FROM camera_presets WHERE name = ?", (name,)) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d["sensor"], d["preprocess"] = json.loads(d["sensor"]), json.loads(d["preprocess"])
        return d

    async def save_preset(self, name: str, sensor: dict, preprocess: dict, updated: str) -> None:
        await self.conn.execute(
            "INSERT INTO camera_presets (name, sensor, preprocess, updated) VALUES (?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET sensor = excluded.sensor, preprocess = excluded.preprocess, "
            "updated = excluded.updated", (name, json.dumps(sensor), json.dumps(preprocess), updated))
        await self.conn.commit()

    async def delete_preset(self, name: str) -> bool:
        cur = await self.conn.execute("DELETE FROM camera_presets WHERE name = ?", (name,))
        await self.conn.commit()
        return cur.rowcount > 0

    # ---- outbox ----
    async def outbox_add(self, created: str, payload: dict) -> None:
        await self.conn.execute("INSERT INTO outbox (created, payload, tries) VALUES (?,?,0)",
                                (created, json.dumps(payload)))
        await self.conn.commit()

    async def outbox_list(self, limit: int = 20) -> list[dict]:
        rows = await self._all("SELECT * FROM outbox ORDER BY tries, id LIMIT ?", (limit,))
        for r in rows:
            r["payload"] = json.loads(r["payload"])
        return rows

    async def outbox_count(self) -> int:
        async with self.conn.execute("SELECT COUNT(*) FROM outbox") as cur:
            return (await cur.fetchone())[0]

    async def outbox_delete(self, row_id: int) -> None:
        await self.conn.execute("DELETE FROM outbox WHERE id = ?", (row_id,))
        await self.conn.commit()

    async def outbox_fail(self, row_id: int) -> None:
        await self.conn.execute("UPDATE outbox SET tries = tries + 1 WHERE id = ?", (row_id,))
        await self.conn.commit()
