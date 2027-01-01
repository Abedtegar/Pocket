"""HP anak: satu HP yang dipasangkan dengan token khusus, hanya boleh mengirim lokasi dan tombol darurat.

Dekat vest dibuktikan dengan kode BLE yang dipancarkan vest (sensors/beacon.py) atau dengan permintaan yang masuk lewat
HTTPS hotspot (`api/tls.mark_local`). Kode acak, berganti tiap menit, dan hanya dipantulkan oleh HP.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from collections import deque

log = logging.getLogger(__name__)

SETTING_KEY = "child_phone"
MAX_AGE_S = 600
BACK_REPORTS = 2        # laporan berturut-turut sebelum HP dipakai lagi setelah sempat jauh


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()   # token acak 256 bit: hash cepat sudah cukup


class ChildLink:
    def __init__(self, cfg, state, db):
        self.cfg = cfg
        self.state = state
        self.db = db
        self._hash: str | None = None
        self.yolo: dict = {}                        # pengaturan bantuan YOLO (vision/assist.py)
        self._codes: deque[str] = deque(maxlen=3)   # sekarang + 2 sebelumnya
        self._proof_at: float | None = None         # monotonic bukti dekat terakhir
        self._reports = 0                           # laporan dekat berturut-turut
        self.on_change = lambda paired: None        # menyalakan / mematikan pemancar kode

    async def load(self) -> None:
        self._set(await self.db.get_setting(SETTING_KEY, None))

    def _set(self, saved: dict | None) -> None:
        self._hash = (saved or {}).get("hash")
        self.yolo = (saved or {}).get("yolo") or {}
        self._proof_at, self._reports = None, 0
        self.state.update("child", paired=self.paired, name=(saved or {}).get("name"), near=False, near_via=None,
                          last_seen=None, lat=None, lon=None, acc_m=None, fix_ts=None, battery=None)
        self.on_change(self.paired)

    @property
    def paired(self) -> bool:
        return self._hash is not None

    async def pair(self, name: str) -> str:
        """Token baru; HP anak sebelumnya otomatis tidak berlaku."""
        token = secrets.token_urlsafe(32)
        saved = {"hash": _hash(token), "name": name[:40]}
        await self.db.set_setting(SETTING_KEY, saved)
        self._set(saved)
        log.info("HP anak dipasangkan: %s", saved["name"])
        return token

    async def set_yolo(self, settings: dict) -> None:
        self.yolo = settings
        await self.db.set_setting(SETTING_KEY, {**await self.db.get_setting(SETTING_KEY, {}), "yolo": settings})

    async def unpair(self) -> None:
        await self.db.set_setting(SETTING_KEY, None)
        self._set(None)
        log.info("HP anak dilepas")

    def valid(self, token: str) -> bool:
        return self._hash is not None and hmac.compare_digest(_hash(token), self._hash)

    # ---- kode BLE ----
    def new_code(self) -> bytes:
        return secrets.token_bytes(8)

    def code_sent(self, code: bytes) -> None:
        self._codes.append(code.hex())

    # ---- laporan dari HP ----
    def report(self, *, code: str | None, local: bool, lat: float | None, lon: float | None, acc_m: float | None,
               age_s: float, battery: int | None) -> bool:
        """Return True bila HP dekat vest. Lokasi dari HP yang jauh tidak disimpan."""
        now = time.monotonic()
        via = "hotspot" if local else "ble" if code and code.lower() in self._codes else None
        if via:
            self._proof_at = now
        self.expire(now)
        near = self._proof_at is not None
        self.state.update("child", last_seen=time.time(), battery=battery, **({"near_via": via} if via else {}))
        if not near:
            return False
        self._reports += 1
        self.state.update("child", near=self._reports >= BACK_REPORTS)
        if lat is not None and lon is not None and age_s <= MAX_AGE_S:
            self.state.update("child", lat=round(lat, 6), lon=round(lon, 6), acc_m=acc_m,
                              fix_ts=time.time() - max(0.0, age_s))
        return True

    def expire(self, now: float | None = None) -> None:
        """Dipanggil tiap detik: tanpa bukti dekat selama `child.near_s`, atau laporan berhenti, HP dianggap jauh."""
        now = time.monotonic() if now is None else now
        if self._proof_at is not None and now - self._proof_at > float(self.cfg.get("child.near_s", 60)):
            self._proof_at, self._reports = None, 0
            self.state.update("child", near=False, near_via=None)
