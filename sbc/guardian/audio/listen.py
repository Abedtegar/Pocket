"""Dengar langsung: suara mikrofon vest -> dashboard orang tua (`/ws/listen`). Satu pendengar sekaligus.

Di hotspot dikirim PCM 16 kHz; lewat internet µ-law 8 kHz (seperempat kuota). Selama speaker berbunyi atau orang tua
bicara, yang dikirim hening, supaya tidak berdengung (bergantian seperti HT).
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import time
from array import array

from .mic import RATE

log = logging.getLogger(__name__)

MAX_QUEUE = 40          # ±1,3 s; jaringan macet -> suara terlama dibuang, jeda tidak menumpuk
_ulaw: bytes | None = None


class ListenBusy(Exception):
    pass


class ListenUnavailable(Exception):
    pass


def _encode_ulaw(s: int) -> int:
    sign = 0x80 if s < 0 else 0
    s = min(abs(s), 32635) + 132
    exp = s.bit_length() - 8
    return ~(sign | exp << 4 | (s >> (exp + 3)) & 0x0F) & 0xFF


def encode_table() -> bytes:
    """Sampel PCM16 (sebagai 0..65535) -> µ-law."""
    global _ulaw
    if _ulaw is None:
        _ulaw = bytes(_encode_ulaw(i - 65536 if i > 32767 else i) for i in range(65536))
    return _ulaw


def ulaw8k(pcm: bytes) -> bytes:
    """PCM16 16 kHz -> G.711 µ-law 8 kHz (rata-rata tiap dua sampel)."""
    a, table = array("h", pcm), encode_table()
    return bytes([table[(x + y) >> 1 & 0xFFFF] for x, y in zip(a[::2], a[1::2])])


def is_local(scope: dict) -> bool:
    """Hanya memilih mutu suara, bukan izin: HTTPS hotspot atau alamat jaringan rumah."""
    if scope.get("guideo_local"):
        return True
    try:
        return ipaddress.ip_address((scope.get("client") or ("",))[0]).is_private
    except ValueError:
        return False


class ListenManager:
    def __init__(self, cfg, state, mic, speaker=None):
        self.cfg = cfg
        self.state = state
        self.mic = mic
        self.speaker = speaker
        self._queue: asyncio.Queue | None = None
        self._cb = None
        self.started = 0.0

    @property
    def max_s(self) -> float:
        return float(self.cfg.get("mic.listen_max_s", 300))

    def start(self) -> None:
        """Dipanggil di event loop."""
        if self._queue is not None:
            raise ListenBusy("sedang didengarkan HP lain")
        if not self.mic.enabled:
            raise ListenUnavailable("mikrofon dimatikan di Pengaturan")
        if not self.mic.live:
            raise ListenUnavailable("mikrofon vest tidak mengirim suara")
        loop, q = asyncio.get_running_loop(), asyncio.Queue(maxsize=MAX_QUEUE)

        def put(pcm: bytes) -> None:
            if q.full():
                q.get_nowait()
            q.put_nowait(pcm)

        def cb(pcm: bytes, muted: bool) -> None:   # thread USB
            loop.call_soon_threadsafe(put, bytes(len(pcm)) if muted else pcm)

        self._queue, self._cb, self.started = q, cb, time.monotonic()
        self.mic.add_listener(cb)
        self.state.update("mic", listening=True, listen_since=time.time())
        beep = self.cfg.get("mic.listen_sound", "listen.wav")
        if beep and self.speaker:
            self.speaker.play(beep, priority=1)
        log.info("dengar langsung dimulai")

    async def read(self, chunks: int) -> bytes | None:
        """Gabungan `chunks` potongan berikutnya; None = batas waktu sesi atau mikrofon mati."""
        out = []
        while len(out) < chunks:
            if time.monotonic() - self.started > self.max_s:
                return None
            try:
                out.append(await asyncio.wait_for(self._queue.get(), 3))
            except asyncio.TimeoutError:
                return None
        return b"".join(out)

    def stop(self) -> float:
        dur = time.monotonic() - self.started
        self.mic.remove_listener(self._cb)
        self._queue = self._cb = None
        self.state.update("mic", listening=False, listen_since=None)
        log.info("dengar langsung selesai: %.0f s", dur)
        return dur


__all__ = ["ListenManager", "ListenBusy", "ListenUnavailable", "ulaw8k", "is_local", "RATE"]
