"""Notifikasi Telegram Bot ke orang tua, dengan outbox untuk saat internet mati (plan.md 7.3)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

import httpx

log = logging.getLogger(__name__)

TITLES = {
    "panic": "⚠️ [PANIC] Tombol darurat ditekan",
    "weapon": "⚠️ [SENJATA] Terdeteksi senjata tajam",
    "hr_high": "❤️ [DETAK JANTUNG] Terlalu tinggi",
    "hr_low": "❤️ [DETAK JANTUNG] Terlalu rendah",
    "zone_enter": "📍 [ZONA RAWAN] Memasuki zona rawan",
    "camera_offline": "📴 [KAMERA] Kamera vest terputus",
    "band_offline": "📴 [BAND] Band detak jantung terputus",
    "glasses_offline": "📴 [KACAMATA] Kacamata terputus",  # riwayat/outbox sebelum smart vest
    "battery_low": "🔋 [BATERAI] Baterai vest rendah",
    "battery_critical": "🪫 [BATERAI] Baterai vest kritis",
    "gps_lost": "🛰️ [GPS] Sinyal GPS hilang",
    "scream": "🔊 [SUARA] Terdengar teriakan atau tangisan",
    "help_call": "🆘 [SUARA] Terdengar teriakan minta tolong",
    "distress": "🆘 [BAHAYA] Teriakan atau perkelahian disertai tanda bahaya lain",
    "fight": "👀 [KAMERA] Terlihat perkelahian",
    "listen": "👂 [DENGAR] Dengar langsung dipakai",
    "fault": "🛠️ [PERIKSA] Ada bagian vest yang tidak bekerja",
    "child_battery": "🪫 [HP ANAK] Baterai HP anak hampir habis",
    "test": "✅ [UJI] Pesan uji Guardian",
    "custom": "📝 [ATURAN]",
}
OFFLINE_REASON = {"usb": "kabel USB kamera terputus", "sensor": "sensor kamera rusak", "no_frame": "tidak ada gambar",
                  "ble": "di luar jangkauan atau mati", "no_data": "tidak mengirim data"}
DISTRESS_WITH = {"hr": "detak jantung tinggi", "weapon": "benda tajam terlihat", "scream": "teriakan atau tangisan"}
LOC_SRC = {"gps": "GPS vest", "phone": "HP anak", "last_known": "lokasi terakhir", "none": "tidak ada"}


MAX_REJECT = 100        # pesan yang terus ditolak Telegram dibuang setelah sekian percobaan (±50 menit)


class TelegramRejected(RuntimeError):
    """Isi pesan ini ditolak Telegram: mengulang tidak menolong, dan pesan lain tetap bisa terkirim."""


def format_message(ev: dict, now_tz) -> str:
    title = TITLES.get(ev["type"], f"[{ev['type']}]")
    if ev["type"] == "custom" and (ev.get("data") or {}).get("title"):
        title = f"{TITLES['custom']} {ev['data']['title']}"
    try:
        t = datetime.fromisoformat(ev["ts"]).strftime("%d-%m-%Y %H:%M:%S")
    except (ValueError, TypeError):
        t = str(ev.get("ts"))
    data = ev.get("data") or {}
    lines = [title, f"Waktu: {t}"]
    if ev["type"] == "weapon" and data.get("label"):
        lines.append(f"Objek: {data['label']} ({float(data.get('conf', 0)) * 100:.0f}%)")
    if data.get("what"):
        lines.append(str(data["what"]))
    if ev["type"] == "panic" and data.get("source") == "phone":
        lines.append("Dari: HP anak")
    if ev["type"] == "distress" and data.get("with"):
        lines.append("Perkelahian terlihat di kamera" if data.get("cause") == "fight" else "Teriakan atau tangisan terdengar")
        lines.append(f"Bersama: {DISTRESS_WITH.get(data['with'], data['with'])}")
    if ev["type"] == "zone_enter" and data.get("zone"):
        lines.append(f"Zona: {data['zone']} (radius {data.get('radius_m')} m)")
    if ev["type"] in ("battery_low", "battery_critical") and data.get("pct") is not None:
        lines.append(f"Baterai: {data['pct']}% ({data.get('voltage', 0):.2f} V)")
    if ev["type"] in ("camera_offline", "band_offline") and data.get("reason"):
        lines.append(f"Penyebab: {OFFLINE_REASON.get(data['reason'], data['reason'])}")
    if ev.get("lat") is not None:
        age = data.get("loc_age_s")
        age_txt = f", {age} dtk lalu" if age is not None else ""
        lines.append(f"Lokasi: https://maps.google.com/?q={ev['lat']:.4f},{ev['lon']:.4f} "
                     f"({LOC_SRC.get(ev.get('loc_src'), ev.get('loc_src'))}{age_txt})")
    else:
        lines.append("Lokasi: tidak tersedia")
    if data.get("bpm"):
        lines.append(f"Detak jantung: {data['bpm']} bpm")
    return "\n".join(lines)


class Telegram:
    def __init__(self, cfg, db, snapshots, audio=None):
        self.cfg = cfg
        self.db = db
        self.snapshots = snapshots
        self.audio = audio  # AudioStore: rekaman kejadian
        self.token = cfg.env["TELEGRAM_TOKEN"]
        self.chat_id = cfg.env["TELEGRAM_CHAT_ID"]
        self.enabled = bool(cfg.get("telegram.enabled", True) and self.token and self.chat_id)
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=8.0))
        self._lock = asyncio.Lock()
        if not self.enabled:
            log.warning("Telegram nonaktif (cek telegram.enabled, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID)")

    @property
    def base(self) -> str:
        return f"https://api.telegram.org/bot{self.token}"

    async def _call(self, method: str, data: dict, files: dict | None = None) -> dict:
        try:
            r = await self.client.post(f"{self.base}/{method}", data=data, files=files)
            body = r.json()
        except Exception as e:
            # pesan error httpx bisa memuat URL lengkap (berisi token) -> sensor sebelum masuk log/respons API
            raise RuntimeError(f"Telegram {method}: {type(e).__name__}: "
                               f"{str(e).replace(self.token, '<token>')}") from None
        if not body.get("ok"):
            why = str(body.get("description"))
            # token salah, bot dikeluarkan, atau grup tidak ditemukan berlaku untuk semua pesan, jadi bukan salah isinya
            bad = body.get("error_code") in (400, 413) and "chat not found" not in why.lower()
            raise (TelegramRejected if bad else RuntimeError)(f"Telegram {method} gagal: {why}")
        return body

    async def send_text(self, text: str) -> None:
        await self._call("sendMessage", {"chat_id": self.chat_id, "text": text,
                                         "disable_web_page_preview": "true"})

    async def send_photo(self, jpeg: bytes, caption: str) -> None:
        async with self._lock:
            await self._call("sendPhoto", {"chat_id": self.chat_id, "caption": caption[:1024]},
                             files={"photo": ("kamera.jpg", jpeg, "image/jpeg")})

    async def send_location(self, lat: float, lon: float) -> None:
        async with self._lock:
            await self._call("sendLocation", {"chat_id": self.chat_id, "latitude": lat, "longitude": lon})

    async def _send_event(self, ev: dict) -> None:
        text = format_message(ev, self.cfg.tz)
        path = self.snapshots.resolve(ev["snapshot"]) if ev.get("snapshot") else None
        sent = False
        if path is not None:
            try:
                with open(path, "rb") as f:
                    await self._call("sendPhoto", {"chat_id": self.chat_id, "caption": text[:1024]},
                                     files={"photo": (path.name, f.read(), "image/jpeg")})
                sent = True
            except (TelegramRejected, OSError) as e:
                log.warning("foto %s tidak bisa dikirim, hanya teks: %s", ev["type"], e)
        if not sent:
            await self.send_text(text)
        if ev.get("lat") is not None and ev["type"] in ("panic", "weapon", "hr_high", "hr_low",
                                                         "battery_critical", "zone_enter", "help_call", "distress"):
            try:
                await self._call("sendLocation", {"chat_id": self.chat_id, "latitude": ev["lat"],
                                                  "longitude": ev["lon"]})
            except RuntimeError as e:       # tautan petanya sudah ada di teks; jangan mengirim ulang semuanya
                log.warning("peta tidak terkirim: %s", e)

    async def notify(self, ev: dict) -> bool:
        """Kirim event; gagal -> masuk outbox. Return True jika terkirim."""
        try:
            async with self._lock:
                await self._send_event(ev)
            return True
        except Exception as e:
            log.warning("Telegram gagal, masuk outbox: %s", e)
            await self.db.outbox_add(self.cfg.now_iso(), {"event": ev})
            return False

    async def _send_audio(self, rel: str, caption: str) -> None:
        path = self.audio.resolve(rel) if self.audio else None
        if path is None:  # sudah dihapus retensi
            return
        await self._call("sendVoice", {"chat_id": self.chat_id, "caption": caption[:1024]},
                         files={"voice": (path.name, path.read_bytes(), "audio/ogg")})

    async def send_clip(self, rel: str, caption: str) -> bool:
        """Kirim rekaman kejadian (Ogg Opus); gagal -> outbox."""
        try:
            async with self._lock:
                await self._send_audio(rel, caption)
            return True
        except Exception as e:
            log.warning("rekaman gagal dikirim ke Telegram, masuk outbox: %s", e)
            await self.db.outbox_add(self.cfg.now_iso(), {"audio": rel, "text": caption})
            return False

    async def outbox_worker(self, bus=None) -> None:
        while True:
            await asyncio.sleep(float(self.cfg.get("telegram.retry_interval_s", 30)))
            if self.enabled:
                try:
                    await self.drain(bus)
                except Exception:       # database terkunci atau disk penuh: antreannya dicoba lagi, bukan berhenti selamanya
                    log.exception("antrean Telegram")

    async def drain(self, bus=None) -> None:
        """Satu putaran antrean. Yang ditolak dilewati, supaya tidak menahan pesan di belakangnya."""
        for row in await self.db.outbox_list():
            ev = row["payload"].get("event")
            try:
                async with self._lock:
                    if ev:
                        await self._send_event(ev)
                    elif row["payload"].get("audio"):
                        await self._send_audio(row["payload"]["audio"], row["payload"].get("text", ""))
                    else:
                        await self.send_text(row["payload"].get("text", ""))
            except TelegramRejected as e:
                if row["tries"] + 1 >= MAX_REJECT:
                    log.error("pesan dibuang, selalu ditolak Telegram: %s", e)
                    await self.db.outbox_delete(row["id"])
                else:
                    await self.db.outbox_fail(row["id"])
                continue
            except Exception as e:
                log.info("outbox belum terkirim (%s)", e)
                return                  # internet kemungkinan masih mati
            await self.db.outbox_delete(row["id"])
            if ev:
                await self.db.mark_notified(ev["id"])
                if bus:
                    bus.publish("event_update", {"id": ev["id"], "notified": True})
            log.info("outbox terkirim: %s", ev["type"] if ev else "teks")

    async def close(self) -> None:
        await self.client.aclose()
