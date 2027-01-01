"""Login dashboard: password (pengelola) atau kode undangan (pemantau) -> cookie bertanda tangan berisi id perangkat.

Hak diperiksa di sini dari daftar perangkat (`guardian/devices.py`), bukan dari isi cookie: mencabut perangkat atau
mengganti perannya langsung berlaku.
"""
from __future__ import annotations

import logging
import re
import secrets
from pathlib import Path

import bcrypt
from fastapi import HTTPException, Request, WebSocket
from itsdangerous import BadSignature, URLSafeTimedSerializer

from ..devices import ADMIN, NO_LOGIN, Devices

log = logging.getLogger(__name__)

COOKIE = "guardian_session"
MAX_AGE = 365 * 24 * 3600     # HP penerima alarm jangan keluar sendiri; HP yang hilang dicabut dari menu Perangkat
# selain membaca, pemantau hanya boleh menandai kejadian dan mengatur notifikasi HP-nya sendiri
MONITOR_WRITE = re.compile(r"/api/(events/[^/]+/ack|events/ack_all|push/(subscribe|unsubscribe))")


class Auth:
    def __init__(self, password_hash: str, secret: str, data_dir: Path, devices: Devices):
        self.password_hash = password_hash.strip()
        self.devices = devices
        if not secret:
            f = data_dir / "session_secret"
            data_dir.mkdir(parents=True, exist_ok=True)
            if not f.exists():
                f.write_text(secrets.token_urlsafe(48))
            secret = f.read_text().strip()
        self.serializer = URLSafeTimedSerializer(secret, salt="guardian")
        self.enabled = bool(self.password_hash)
        if not self.enabled:
            log.warning("WEB_PASSWORD_HASH kosong: web TANPA login (isi .env sebelum dipakai di lapangan)")

    def check_password(self, password: str) -> bool:
        if not self.enabled:
            return True
        try:
            return bcrypt.checkpw(password.encode(), self.password_hash.encode())
        except ValueError:
            log.error("WEB_PASSWORD_HASH bukan hash bcrypt yang valid")
            return False

    def make_token(self, device_id: str) -> str:
        return self.serializer.dumps({"d": device_id})

    def _id(self, token: str | None) -> str | None:
        try:
            data = self.serializer.loads(token or "", max_age=MAX_AGE)
        except BadSignature:
            return None
        return data.get("d") if isinstance(data, dict) else None    # cookie lama tanpa id: masuk ulang sekali

    def device(self, token: str | None) -> dict | None:
        """Perangkat pemilik cookie; None = belum masuk, kedaluwarsa, atau sudah dicabut."""
        return self.devices.get(self._id(token)) if self.enabled else NO_LOGIN

    def revoked(self, token: str | None) -> bool:
        """Cookie asli, tetapi perangkatnya sudah dicabut: HP menghapus data anak yang disimpannya."""
        id_ = self._id(token) if self.enabled else None
        return id_ is not None and self.devices.get(id_) is None


def require_auth(request: Request) -> None:
    dev = request.app.state.auth.device(request.cookies.get(COOKIE))
    if dev is None:
        raise HTTPException(status_code=401, detail="login diperlukan")
    if dev["role"] != ADMIN and request.method not in ("GET", "HEAD") and not MONITOR_WRITE.fullmatch(request.url.path):
        raise HTTPException(status_code=403, detail="hanya pengelola yang bisa mengubah ini")
    request.state.device = dev


def ws_device(ws: WebSocket) -> dict | None:
    return ws.app.state.auth.device(ws.cookies.get(COOKIE))
