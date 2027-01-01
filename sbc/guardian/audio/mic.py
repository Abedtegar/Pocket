"""Suara mikrofon vest (XIAO, paket USB jenis 05) -> penampung RAM + pendengar.

`push()` dipanggil thread kamera USB. Celah paket diisi hening menurut nomor sampel, sehingga waktu rekaman tidak
bergeser. Suara hanya ada di RAM; yang menulis ke disk hanya clips.py, dan hanya untuk kejadian.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Callable

log = logging.getLogger(__name__)

RATE = 16000            # PCM16 mono; HARUS sama dengan MIC_RATE di kamera esp32s3/include/config.h
MAX_GAP_S = 2.0         # celah lebih panjang dari ini = mikrofon sempat mati, bukan paket hilang
LIVE_S = 3.0            # tanpa paket selama ini -> mikrofon dianggap tidak aktif
ASK_EVERY_S = 5.0

Listener = Callable[[bytes, bool], None]   # (pcm, sedang dibisukan karena speaker berbunyi)


class MicHub:
    def __init__(self, cfg, state, send_cmd: Callable[[dict], bool], sounding: Callable[[], bool] = lambda: False):
        self.cfg = cfg
        self.state = state
        self.send_cmd = send_cmd          # UsbCamera.send_cmd
        self.sounding = sounding          # speaker berbunyi atau orang tua sedang bicara
        self._lock = threading.Lock()
        self._buf = bytearray()
        self._end = 0                     # nomor mutlak sampel sesudah akhir penampung (terus naik)
        self._next: int | None = None     # nomor sampel yang diharapkan dari XIAO
        self._last = 0.0                  # monotonic paket terakhir
        self._mute_until = 0.0
        self._listeners: list[Listener] = []
        self.lost = 0                     # sampel hilang (diganti hening)

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("mic.enabled", True))

    @property
    def live(self) -> bool:
        return self.enabled and time.monotonic() - self._last < LIVE_S

    @property
    def keep_s(self) -> float:
        return float(self.cfg.get("mic.clip_before_s", 10)) + float(self.cfg.get("mic.clip_after_s", 10)) + 2

    def add_listener(self, cb: Listener) -> None:
        self._listeners.append(cb)

    def remove_listener(self, cb: Listener) -> None:
        if cb in self._listeners:
            self._listeners.remove(cb)

    # ---- dari thread USB ----
    def push(self, first: int, pcm: bytes) -> None:
        if not self.enabled or len(pcm) < 2:
            return
        pcm = pcm[:len(pcm) // 2 * 2]
        n, now = len(pcm) // 2, time.monotonic()
        pad = b""
        with self._lock:
            if self._next is not None:
                gap = (first - self._next) & 0xFFFFFFFF
                if gap > MAX_GAP_S * RATE or now - self._last > MAX_GAP_S:
                    self._buf.clear()     # XIAO reboot / mikrofon sempat mati: suara lama jangan disambung
                elif gap:
                    self.lost += gap
                    pad = bytes(gap * 2)
            self._next = (first + n) & 0xFFFFFFFF
            self._last = now
            self._buf += pad + pcm
            self._end += (len(pad) + len(pcm)) // 2
            extra = len(self._buf) - int(self.keep_s * RATE) * 2
            if extra > 0:
                del self._buf[:extra]
        if self.sounding():
            self._mute_until = now + float(self.cfg.get("mic.mute_tail_s", 0.3))
        muted = now < self._mute_until
        for cb in list(self._listeners):
            try:
                cb(pad + pcm, muted)
            except Exception:
                log.exception("pendengar mikrofon gagal")

    # ---- untuk rekaman ----
    def position(self) -> int:
        """Nomor sampel saat ini; dipakai sebagai titik waktu kejadian."""
        with self._lock:
            return self._end

    def slice(self, start: int, end: int) -> bytes:
        """PCM antara dua nomor sampel, sejauh masih ada di penampung."""
        with self._lock:
            base = self._end - len(self._buf) // 2
            return bytes(self._buf[max(0, start - base) * 2:max(0, end - base) * 2])

    # ---- nyala / mati ----
    def apply(self) -> None:
        """Kirim keinginan nyala/mati ke XIAO (saat tersambung, saat pengaturan berubah)."""
        self.send_cmd({"mic": self.enabled})
        if not self.enabled:
            with self._lock:
                self._buf.clear()
                self._next = None
        self.refresh_state()

    def refresh_state(self) -> None:
        self.state.update("mic", enabled=self.enabled, live=self.live, lost_ms=round(self.lost * 1000 / RATE))

    async def watch(self) -> None:
        """Perintah nyala bisa hilang (XIAO baru reboot): minta lagi selama belum ada suara."""
        last_ask = 0.0
        while True:
            await asyncio.sleep(1)
            self.refresh_state()
            now = time.monotonic()
            if self.enabled and not self.live and now - last_ask >= ASK_EVERY_S:
                last_ask = now
                self.send_cmd({"mic": True})
