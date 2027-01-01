"""Thread pembaca kamera vest (XIAO ESP32S3) lewat USB serial. Hanya menyimpan frame JPEG terbaru.

Web dan vision membaca frame dari sini. Kabel dicabut / XIAO reboot -> port dibuka ulang otomatis, lalu
bus "camera_online" dipublikasikan supaya parameter sensor dikirim ulang.
"""
from __future__ import annotations

import json
import logging
import queue
import threading
import time
from typing import Callable

import serial

from . import usb_protocol as P

log = logging.getLogger(__name__)

HELLO_EVERY_S = 3.0    # ulangi hello sampai XIAO menjawab
SILENT_REOPEN_S = 10.0  # port terbuka tanpa paket selama ini -> tutup dan buka ulang


class UsbCamera(threading.Thread):
    def __init__(self, port: str, state, bus=None):
        super().__init__(name="usb_camera", daemon=True)
        self.port = port
        self.state = state
        self.bus = bus
        self._stop = threading.Event()
        self._reconnect = threading.Event()
        self._cond = threading.Condition()
        self._jpeg: bytes | None = None
        self._ts = 0.0
        self._seq = 0
        self._fps = 0.0
        self._callbacks: list[Callable[[bytes, float], None]] = []
        self.on_audio: Callable[[int, bytes], None] | None = None  # (nomor sampel pertama, PCM16)
        self._tx: queue.Queue[bytes] = queue.Queue(maxsize=50)
        self._tx_seq = 0
        self._linked = False         # XIAO sudah menjawab sejak port dibuka
        self._uptime: float | None = None
        self._cam_ok: bool | None = None
        self._open_err: str | None = None

    # ---- API untuk konsumen ----
    def add_frame_callback(self, cb: Callable[[bytes, float], None]) -> None:
        self._callbacks.append(cb)

    def remove_frame_callback(self, cb: Callable[[bytes, float], None]) -> None:
        if cb in self._callbacks:
            self._callbacks.remove(cb)

    def latest(self) -> tuple[bytes | None, float, int]:
        with self._cond:
            return self._jpeg, self._ts, self._seq

    def latest_fresh(self, max_age_s: float) -> bytes | None:
        """Frame terbaru, atau None bila sudah lebih tua dari `max_age_s` (kamera mati)."""
        jpeg, ts, _ = self.latest()
        return jpeg if jpeg and time.time() - ts <= max_age_s else None

    def wait_new(self, last_seq: int, timeout: float = 1.0) -> tuple[bytes | None, float, int]:
        with self._cond:
            if self._seq == last_seq:
                self._cond.wait(timeout)
            return self._jpeg, self._ts, self._seq

    def reconnect(self) -> None:
        self._reconnect.set()

    def stop(self) -> None:
        self._stop.set()

    # ---- perintah ke XIAO (aman dari thread mana pun) ----
    def set_camera(self, params: dict) -> bool:
        """False bila kamera belum tersambung; preset dikirim ulang saat tersambung."""
        return self._linked and self._send(P.T_CAMERA_SET, params)

    def send_cmd(self, cmd: dict) -> bool:
        return self._linked and self._send(P.T_CMD, cmd)

    def _send(self, type_: int, obj: dict) -> bool:
        try:
            self._tx.put_nowait(P.encode(type_, json.dumps(obj).encode(), self._tx_seq))
        except queue.Full:
            return False
        self._tx_seq += 1
        return True

    # ---- thread ----
    def _publish(self, jpeg: bytes) -> None:
        now = time.time()
        with self._cond:
            if self._ts:
                dt = now - self._ts
                if dt > 0:
                    inst = 1.0 / dt
                    self._fps = inst if self._fps == 0 else 0.9 * self._fps + 0.1 * inst
            self._jpeg = jpeg
            self._ts = now
            self._seq += 1
            self._cond.notify_all()
        self.state.update("stream", connected=True, last_frame=now, fps=round(self._fps, 1))
        for cb in list(self._callbacks):
            try:
                cb(jpeg, now)
            except Exception:
                log.exception("callback frame gagal")

    def _online(self) -> None:
        self._linked = True
        log.info("kamera vest tersambung di %s", self.port)
        if self.bus:
            self.bus.publish_threadsafe("camera_online", True)

    def handle(self, type_: int, payload: bytes) -> None:
        if type_ == P.T_FRAME:
            if payload[:2] == b"\xff\xd8":
                self._publish(payload)
            return
        if type_ == P.T_AUDIO:
            if self.on_audio and len(payload) > 4:
                self.on_audio(*P.decode_audio(payload))
            return
        text = payload.decode("utf-8", errors="replace")
        if type_ == P.T_LOG:
            log.info("kamera: %s", text.strip())
            return
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            log.warning("paket kamera jenis %d bukan objek JSON", type_)
            return
        now = time.time()
        if type_ == P.T_STATUS:
            self.state.update("camera", last_status=now,
                              **{k: data.get(k) for k in ("uptime", "heap", "cam_ok", "dropped", "fw")})
            self.state.update("mic", hw_ok=data.get("mic_ok"), dropped=data.get("mic_dropped"))
            self.state.update("raw", camera_status={"payload": data, "ts": now})
            up = data.get("uptime")
            restarted = isinstance(up, (int, float)) and self._uptime is not None and up < self._uptime
            self._uptime = up if isinstance(up, (int, float)) else None
            recovered, self._cam_ok = self._cam_ok is False and data.get("cam_ok") is True, data.get("cam_ok")
            if not self._linked or restarted or recovered:      # sensor yang baru hidup lagi memakai setelan bawaan
                self._online()
        elif type_ == P.T_CAMERA_STATE:
            self.state.update("camera", esp_state=data)
            if data.get("errors"):
                log.warning("parameter kamera ditolak XIAO: %s", data["errors"])

    def _session(self, ser) -> None:
        dec = P.Decoder()
        last_rx = time.monotonic()
        last_hello = None
        while not self._stop.is_set() and not self._reconnect.is_set():
            now = time.monotonic()
            if not self._linked and (last_hello is None or now - last_hello >= HELLO_EVERY_S):
                last_hello = now
                self._send(P.T_CMD, {"hello": True})
            try:
                while True:
                    ser.write(self._tx.get_nowait())
            except queue.Empty:
                pass
            data = ser.read(max(1, ser.in_waiting))
            packets = dec.feed(data) if data else []
            for typ, payload in packets:
                self.handle(typ, payload)
            if packets:
                last_rx = time.monotonic()
                self.state.update("raw", camera_link={"bad": dec.bad, "lost": dec.lost, "ts": time.time()})
            elif time.monotonic() - last_rx > SILENT_REOPEN_S:
                raise OSError(f"tidak ada data selama {SILENT_REOPEN_S:.0f} s")

    def run(self) -> None:
        while not self._stop.is_set():
            self._reconnect.clear()
            try:
                with serial.Serial(self.port, 115200, timeout=0.05, write_timeout=1, exclusive=True) as ser:
                    self._open_err = None
                    while not self._tx.empty():  # perintah lama sebelum terputus tidak berlaku lagi
                        self._tx.get_nowait()
                    self._session(ser)
            except Exception as e:  # port tidak ada, kabel dicabut, tulis macet
                if str(e) != self._open_err:  # jangan penuhi log saat kabel lama tidak terpasang
                    log.warning("kamera USB: %s", e)
                    self._open_err = str(e)
            self._linked = False
            self._uptime = None
            self._fps = 0.0
            self.state.update("stream", connected=False, fps=0.0)
            if not self._reconnect.is_set():
                self._stop.wait(1.0)
