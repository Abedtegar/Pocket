"""Batas untuk yang belum masuk. Alamat vest terbuka di internet (Tailscale Funnel), jadi siapa pun bisa mengirim permintaan.

LoginGate: percobaan password dibatasi untuk semua orang sekaligus (IP di belakang Funnel bisa berganti-ganti), terpisah
antara hotspot dan internet supaya gangguan dari internet tidak mengunci orang tua di rumah. Pemeriksaannya di satu thread
sendiri, bukan di kumpulan thread yang dipakai jalur alarm.
BodyLimit: ukuran kiriman dihitung sebelum masuk RAM.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from fastapi import HTTPException, Request

log = logging.getLogger(__name__)

WINDOW_S, MAX_TRIES = 300, 10       # percobaan salah per jendela waktu
ANON_BYTES = 16 * 1024
USER_BYTES = 1024 * 1024


class LoginGate:
    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="login")
        self._tries: dict[bool, deque[float]] = {True: deque(), False: deque()}     # hotspot, internet

    async def run(self, request: Request, quick: Callable[[], object], slow: Callable[[], bool]):
        """Hasil `quick()` (kode undangan), atau True bila `slow()` (password) benar, atau None. 429 bila terlalu sering."""
        local = bool(request.scope.get("guideo_local"))
        tries, now = self._tries[local], time.monotonic()
        while tries and now - tries[0] > WINDOW_S:
            tries.popleft()
        if len(tries) >= MAX_TRIES:
            raise HTTPException(429, "Terlalu banyak percobaan. Tunggu 5 menit" + ("." if local else ", atau masuk lewat hotspot GUIDEO."))
        tries.append(now)           # dicatat sebelum diperiksa, jadi kiriman serentak ikut terhitung
        ok = quick() or await asyncio.get_running_loop().run_in_executor(self._pool, slow) or None
        if ok:
            tries.remove(now)
        else:
            log.warning("login salah dari %s (%s), %d dalam %d menit", request.client and request.client.host,
                        "hotspot" if local else "internet", len(tries), WINDOW_S // 60)
            await asyncio.sleep(1.0)
        return ok


class TooLarge(Exception):
    pass


class BodyLimit:
    """Middleware ASGI. `limit(scope)` = jumlah byte yang boleh dikirim pengirim ini."""

    def __init__(self, app, limit: Callable[[dict], int]):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD"):
            return await self.app(scope, receive, send)
        limit, got = self.limit(scope), 0
        size = dict(scope["headers"]).get(b"content-length", b"0")
        if not size.isdigit() or int(size) > limit:
            body = b'{"detail":"kiriman terlalu besar"}'
            await send({"type": "http.response.start", "status": 413,
                        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), (b"connection", b"close")]})
            return await send({"type": "http.response.body", "body": body})

        async def counted():
            nonlocal got
            msg = await receive()
            got += len(msg.get("body", b""))
            if got > limit:         # tanpa Content-Length
                raise TooLarge("kiriman terlalu besar")
            return msg
        await self.app(scope, counted, send)
