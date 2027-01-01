"""Notifikasi HP lewat Web Push (VAPID): setiap event yang memunculkan pop-up alarm di aplikasi.

Alur: event -> bus "event" -> WebPush.on_event -> layanan push browser (FCM/Apple/Mozilla) -> HP,
juga saat aplikasi ditutup. Syarat: web dibuka lewat HTTPS (Tailscale Funnel) dan HP mengizinkan notifikasi.
Gagal karena internet mati / layanan push sibuk -> diantrekan dan dicoba ulang. Langganan yang sudah tidak
berlaku (404/410) dihapus otomatis.
"""
from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urlparse

from .telegram import LOC_SRC, OFFLINE_REASON, TITLES

log = logging.getLogger(__name__)

# HARUS sama dengan web/app.js onEvent(): severity >= 2 -> pop-up alarm (+ syncAlarms).
POPUP_MIN_SEVERITY = 2
MAX_PENDING = 100

SendFn = Callable[[dict, str], Awaitable[int]]


class PushError(Exception):
    """Kiriman gagal. `retry` = layak dicoba ulang (internet/server push), `gone` = langganan tidak berlaku."""

    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status
        self.gone = status in (404, 410)
        # 401/403: token VAPID bertanggal salah selama jam vest mundur setelah mati listrik, benar lagi setelah NTP
        self.retry = status is None or status in (401, 403, 429) or status >= 500


def shows_popup(ev: dict) -> bool:
    return int(ev.get("severity") or 0) >= POPUP_MIN_SEVERITY


def build_payload(ev: dict) -> dict:
    """Isi notifikasi (judul + baris detail). Ukuran kecil: batas payload push ±4 KB."""
    data = ev.get("data") or {}
    title = TITLES.get(ev["type"], f"[{ev['type']}]")
    if ev["type"] == "custom" and data.get("title"):
        title = f"{TITLES['custom']} {data['title']}"
    if data.get("test") or data.get("source") == "web_test":
        title += " (uji)"
    lines = []
    if data.get("label"):
        conf = data.get("conf")
        lines.append(f"Objek: {data['label']}" + (f" ({float(conf) * 100:.0f}%)" if conf is not None else ""))
    if data.get("bpm"):
        lines.append(f"Detak jantung: {data['bpm']} bpm")
    if data.get("zone"):
        lines.append(f"Zona: {data['zone']}")
    if data.get("pct") is not None:
        lines.append(f"Baterai: {data['pct']}%")
    if data.get("reason"):
        lines.append(f"Penyebab: {OFFLINE_REASON.get(data['reason'], data['reason'])}")
    if ev.get("lat") is not None:
        lines.append(f"Lokasi: {ev['lat']:.5f}, {ev['lon']:.5f} ({LOC_SRC.get(ev.get('loc_src'), ev.get('loc_src'))})")
    else:
        lines.append("Lokasi tidak tersedia")
    try:
        lines.append(datetime.fromisoformat(ev["ts"]).strftime("%d-%m-%Y %H:%M:%S"))
    except (KeyError, ValueError, TypeError):
        pass
    return {"id": ev.get("id"), "seq": ev.get("seq"), "type": ev["type"], "severity": int(ev.get("severity") or 0), "ts": ev.get("ts"),
            "title": title, "body": "\n".join(lines), "url": f"/?alarm={ev.get('id')}"}


def valid_endpoint(endpoint: str) -> bool:
    """Endpoint langganan harus URL https ke host bernama (bukan IP/localhost): server akan POST ke sana."""
    try:
        u = urlparse(endpoint)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host or host == "localhost" or host.endswith(".local") or len(endpoint) > 2048:
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return True


def load_or_create_vapid(path: Path):
    """Kunci VAPID (P-256) disimpan di data/; dibuat sekali. Ganti kunci = semua HP harus aktifkan ulang."""
    from py_vapid import Vapid

    if path.exists():
        return Vapid.from_file(str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    v = Vapid()
    v.generate_keys()
    v.save_key(str(path))
    try:
        path.chmod(0o600)
    except OSError:
        pass
    log.info("kunci VAPID baru dibuat: %s", path)
    return v


def public_key_b64(vapid) -> str:
    from cryptography.hazmat.primitives import serialization

    raw = vapid.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class WebPush:
    def __init__(self, cfg, db, key_path: Path, sender: SendFn | None = None):
        self.cfg = cfg
        self.db = db
        self.enabled = bool(cfg.get("webpush.enabled", True))
        self.subject = str(cfg.get("webpush.subject") or "https://guardian.tail872fdf.ts.net")
        self.ttl = int(cfg.get("webpush.ttl_s", 24 * 3600))
        self.timeout = float(cfg.get("webpush.timeout_s", 15))
        self.vapid = None
        self.public_key = ""
        self._send_fn = sender
        self._pending: list[dict] = []  # {"payload", "endpoints": set, "t": jam}; salinannya di database
        if not self.enabled:
            log.info("Web Push nonaktif (webpush.enabled)")
            return
        try:
            self.vapid = load_or_create_vapid(key_path)
            self.public_key = public_key_b64(self.vapid)
        except Exception as e:
            self.enabled = False
            log.error("Web Push tidak aktif: %s", e)

    # ---- kirim satu ----
    async def _send(self, sub: dict, data: str) -> int:
        if self._send_fn is not None:
            return await self._send_fn(sub, data)
        return await asyncio.to_thread(self._send_blocking, sub, data)

    def _send_blocking(self, sub: dict, data: str) -> int:
        import requests
        from pywebpush import WebPushException, webpush

        info = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
        try:
            r = webpush(info, data, vapid_private_key=self.vapid,
                        vapid_claims={"sub": self.subject},  # dict baru tiap kirim: webpush() mengisi "aud" per endpoint
                        ttl=self.ttl, timeout=self.timeout, headers={"Urgency": "high"})
            return getattr(r, "status_code", 201)
        except WebPushException as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            raise PushError(f"push ditolak ({status})", status) from None
        except requests.RequestException as e:
            raise PushError(f"jaringan: {type(e).__name__}") from None

    async def _deliver(self, payload: dict, endpoints: set[str] | None) -> dict:
        """Kirim ke semua langganan (atau `endpoints`). Return ringkasan + endpoint yang perlu dicoba ulang."""
        subs = await self.db.push_sub_list()
        if endpoints is not None:
            subs = [s for s in subs if s["endpoint"] in endpoints]
        data = json.dumps(payload, ensure_ascii=False)
        res = {"sent": 0, "failed": 0, "removed": 0, "retry": set(), "errors": []}
        for s in subs:
            try:
                await self._send(s, data)
                res["sent"] += 1
            except PushError as e:
                if e.gone:
                    await self.db.push_sub_delete(s["endpoint"])
                    res["removed"] += 1
                    log.info("langganan push kedaluwarsa dihapus (%s)", urlparse(s["endpoint"]).hostname)
                    continue
                res["failed"] += 1
                res["errors"].append(str(e))
                if e.retry:
                    res["retry"].add(s["endpoint"])
                else:
                    log.warning("push ke %s gagal permanen: %s", urlparse(s["endpoint"]).hostname, e)
            except Exception as e:
                res["failed"] += 1
                res["errors"].append(f"{type(e).__name__}: {e}")
                log.exception("push gagal")
        return res

    # ---- dari bus ----
    def on_event(self, ev: dict):
        """Handler bus "event": hanya event yang juga memunculkan pop-up alarm di aplikasi."""
        if self.enabled and shows_popup(ev):
            return self.notify(ev)
        return None

    async def notify(self, ev: dict) -> dict:
        payload = build_payload(ev)
        res = await self._deliver(payload, None)
        if res["retry"]:
            log.warning("push %s belum terkirim ke %d HP, diantrekan: %s",
                        ev["type"], len(res["retry"]), "; ".join(sorted(set(res["errors"])))[:200])
            self._pending.append({"payload": payload, "endpoints": set(res["retry"]), "t": time.time()})
            del self._pending[:-MAX_PENDING]
            await self._save()
        elif res["sent"]:
            log.info("push %s terkirim ke %d HP", ev["type"], res["sent"])
        return res

    async def send_test(self, endpoint: str | None = None) -> dict:
        payload = {"id": f"uji-{int(time.time())}", "type": "test", "severity": 0, "ts": self.cfg.now_iso(),
                   "title": TITLES["test"], "body": "Notifikasi HP berfungsi. Pop-up alarm akan muncul seperti ini.",
                   "url": "/"}
        res = await self._deliver(payload, {endpoint} if endpoint else None)
        res.pop("retry")
        return res

    # ---- antre + coba ulang (internet putus) ----
    async def load(self) -> None:
        """Antrean sebelum vest restart."""
        self._pending = [{**i, "endpoints": set(i["endpoints"])} for i in await self.db.get_setting("push_queue", [])]

    async def _save(self) -> None:
        try:
            await self.db.set_setting("push_queue", [{**i, "endpoints": sorted(i["endpoints"])} for i in self._pending])
        except Exception as e:          # tetap ada di RAM
            log.warning("antrean push tidak tersimpan: %s", e)

    async def retry_once(self) -> None:
        max_age = float(self.cfg.get("webpush.max_age_s", 6 * 3600))
        for item in list(self._pending):        # dilepas satu per satu: gagal di tengah jalan tidak menghilangkan sisanya
            if time.time() - item["t"] > max_age:
                log.warning("push %s dibuang: lebih dari %.0f jam tidak terkirim",
                            item["payload"]["type"], max_age / 3600)
                retry = set()
            else:
                res = await self._deliver(item["payload"], item["endpoints"])
                if res["sent"]:
                    log.info("push antrean %s terkirim ke %d HP", item["payload"]["type"], res["sent"])
                retry = res["retry"]
            if retry == item["endpoints"]:
                continue
            item["endpoints"] = retry
            if not retry and item in self._pending:
                self._pending.remove(item)
            await self._save()

    async def retry_worker(self) -> None:
        while True:
            await asyncio.sleep(float(self.cfg.get("webpush.retry_interval_s", 30)))
            if self.enabled and self._pending:
                try:
                    await self.retry_once()
                except Exception:
                    log.exception("antrean push gagal diproses")

    @property
    def pending(self) -> int:
        return len(self._pending)
