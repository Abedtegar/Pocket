"""HP yang memantau vest. Tiap login = satu perangkat bernama yang bisa dicabut sendiri-sendiri.

Dua peran: `admin` (pengelola, masuk dengan password dashboard) dan `monitor` (pemantau, masuk dengan kode undangan
sekali pakai). Pemantau tidak pernah tahu password, jadi pencabutannya tidak bisa dilewati dengan masuk lagi.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import re
import secrets
import time
from contextlib import contextmanager

log = logging.getLogger(__name__)

SETTING_KEY = "devices"
ADMIN, MONITOR = "admin", "monitor"
CHILD = "child"             # hanya untuk undangan: memasangkan HP anak tanpa mengetik password di sana
MAX_DEVICES = 50
INVITE_S = 600
INVITE_TRIES = 50            # kode salah sebanyak ini -> semua undangan hangus. Di atas batas api/guard.py, supaya orang luar
                             # tidak bisa menghanguskan undangan hanya dengan menebak
SAVE_SEEN_S = 600
NO_LOGIN = {"id": None, "name": "", "role": ADMIN}      # WEB_PASSWORD_HASH kosong


def guess_name(ua: str) -> str:
    """Nama awal dari User-Agent; bisa diganti di dashboard."""
    if m := re.search(r"Android [\d.]+; (?!K\b|wv\b)([^;)]+)", ua):
        return m[1].split(" Build/")[0].strip()[:40]
    for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "HP Android"), ("Windows", "Komputer Windows"),
                      ("Macintosh", "Mac"), ("Linux", "Komputer Linux")):
        if key in ua:
            return name
    return "Perangkat"


class Devices:
    def __init__(self, db):
        self.db = db
        self._d: dict[str, dict] = {}
        self._live: dict[str, dict] = {}            # id -> {ws: "dashboard" | "alarm" | "panggilan" | "yolo" | "suara"}
        self._invites: dict[str, tuple[str, float]] = {}    # kode -> (peran, monotonic kedaluwarsa)
        self._misses = 0
        self._saved = 0.0

    async def load(self) -> None:
        self._d = {d["id"]: d for d in await self.db.get_setting(SETTING_KEY, None) or []}

    async def _save(self) -> None:
        self._saved = time.monotonic()
        await self.db.set_setting(SETTING_KEY, list(self._d.values()))

    def get(self, id_: str | None) -> dict | None:
        return self._d.get(id_) if id_ else None

    async def add(self, name: str, role: str, kind: str) -> dict:
        now = time.time()
        if len(self._d) >= MAX_DEVICES:             # yang paling lama tidak terlihat memberi tempat
            await self.remove(min((d for d in self._d.values() if d["id"] not in self._live) or self._d.values(),
                                  key=lambda d: d["seen"])["id"])
        d = {"id": secrets.token_hex(8), "name": name.strip()[:40] or "Perangkat", "role": role, "kind": kind,
             "created": now, "seen": now, "via": None}
        self._d[d["id"]] = d
        await self._save()
        log.info("perangkat masuk: %s (%s)", d["name"], role)
        return d

    def apps(self) -> list[dict]:
        """HP yang memakai APK, jadi bisa membantu YOLO."""
        return sorted((d for d in self._d.values() if d["kind"] == "aplikasi"), key=lambda d: d["created"])

    async def set_yolo(self, id_: str, settings: dict) -> None:
        self._d[id_]["yolo"] = settings
        await self._save()

    async def update(self, id_: str, name: str | None = None, role: str | None = None) -> dict:
        d = self._d[id_]
        if name and name.strip():
            d["name"] = name.strip()[:40]
        if role:
            d["role"] = role
            await self._close(id_)                  # halaman menyambung lagi dengan hak yang baru
        await self._save()
        return d

    async def remove(self, id_: str) -> bool:
        d = self._d.pop(id_, None)
        if d is None:
            return False
        await self._save()
        await self.db.push_sub_delete_device(id_)   # notifikasi browser HP itu ikut berhenti
        await self._close(id_)
        log.info("perangkat dicabut: %s", d["name"])
        return True

    async def _close(self, id_: str) -> None:
        for ws in list(self._live.get(id_, {})):
            try:
                await asyncio.wait_for(ws.close(code=4401), 2)
            except Exception:                       # sudah tertutup, atau HP-nya hilang dari jaringan
                pass

    # ---- siapa yang sedang tersambung ----
    @contextmanager
    def connected(self, device: dict, ws, kind: str, local: bool):
        id_ = device["id"]
        if id_ is None:
            yield
            return
        self._live.setdefault(id_, {})[ws] = kind
        self._touch(device, local)
        try:
            yield
        finally:
            live = self._live.get(id_, {})
            live.pop(ws, None)
            if not live:
                self._live.pop(id_, None)
            self._touch(device, local)

    def _touch(self, device: dict, local: bool) -> None:
        device.update(seen=time.time(), via="hotspot" if local else "internet")
        if time.monotonic() - self._saved > SAVE_SEEN_S and device["id"] in self._d:
            self._saved = time.monotonic()
            asyncio.ensure_future(self._save())

    def view(self, me: str | None) -> list[dict]:
        now = time.time()
        out = []
        for d in sorted(self._d.values(), key=lambda d: (d["id"] != me, d["role"], d["created"])):
            kinds = set(self._live.get(d["id"], {}).values())
            out.append({"id": d["id"], "name": d["name"], "role": d["role"], "kind": d["kind"], "via": d["via"], "me": d["id"] == me,
                        "online": bool(kinds), "viewing": "dashboard" in kinds, "alarm": "alarm" in kinds,
                        "seen_age_s": 0 if kinds else round(now - d["seen"])})
        return out

    # ---- undangan ----
    def invite(self, role: str) -> dict:
        now = time.monotonic()
        self._invites = {c: v for c, v in self._invites.items() if v[1] > now}
        code = f"{secrets.randbelow(10 ** 8):08d}"
        self._invites[code] = (role, now + INVITE_S)
        self._misses = 0
        return {"code": code, "role": role, "expires_s": INVITE_S}

    def redeem(self, text: str, roles: tuple[str, ...] = (ADMIN, MONITOR)) -> str | None:
        """Peran untuk kode yang benar (kode langsung hangus), None bila bukan kode yang berlaku."""
        code = re.sub(r"[\s-]", "", text)
        if not re.fullmatch(r"\d{8}", code) or not self._invites:
            return None
        now = time.monotonic()
        for known, (role, until) in list(self._invites.items()):
            if until > now and role in roles and hmac.compare_digest(known, code):
                del self._invites[known]
                return role
        self._misses += 1
        if self._misses >= INVITE_TRIES:
            log.warning("terlalu banyak kode undangan salah, semua undangan dihanguskan")
            self._invites.clear()
        return None
