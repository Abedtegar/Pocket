"""Dari suara mikrofon ke event: scream (catatan), distress dan help_call (alarm).

Thread ini mengumpulkan potongan 0,5 s, meminta proses suara menilainya, lalu menggabungkannya dengan detak jantung
dan kandidat benda tajam. Event tetap diputuskan EventEngine (cooldown, foto, speaker, Telegram).
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable

from .mic import RATE
from .worker import SoundWorker

log = logging.getLogger(__name__)

CHUNK_BYTES = RATE          # 0,5 s PCM16
HR_FRESH_S = 10.0


class AlarmFusion:
    """Logika murni: hasil deteksi + tanda bahaya lain -> daftar (event, data)."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.scream_at: float | None = None      # teriakan yang masih menunggu tanda bahaya lain
        self._info: dict = {}

    def update(self, res: dict, now: float, bpm: int | None, weapon_at: float, alarm_at: float) -> list[tuple[str, dict]]:
        """`alarm_at` = alarm lain terakhir (panic/senjata/detak/suara): teriakan tidak membuat alarm kedua."""
        window = float(self.cfg.get("mic.distress_window_s", 30))
        out: list[tuple[str, dict]] = []
        info = {"label": res.get("label"), "score": res.get("score")}
        if res.get("help"):
            self.scream_at = None
            return [("help_call", {"score": res.get("word")})]
        if res.get("scream"):
            self.scream_at, self._info = now, info
        if self.scream_at is None:
            return out
        if now - self.scream_at > window:
            self.scream_at = None
            return out
        sign = None
        if now - weapon_at <= window:
            sign = "weapon"
        elif bpm is not None and bpm >= float(self.cfg.get("heart_rate.high_bpm", 120)):
            sign = "hr"
        if sign and now - alarm_at > window:
            self.scream_at = None
            out.append(("distress", {**self._info, "with": sign}))
        elif res.get("scream"):
            out.append(("scream", info))
        return out


class SoundMonitor(threading.Thread):
    def __init__(self, cfg, state, mic, emit: Callable[[str, dict], None], weapon_at: Callable[[], float] = lambda: 0.0,
                 worker=None):
        super().__init__(name="suara", daemon=True)
        self.cfg, self.state, self.mic, self.emit, self.weapon_at = cfg, state, mic, emit, weapon_at
        self.worker = worker or SoundWorker(cfg.section("mic"), cfg.base_dir, self._ready)
        self.fusion = AlarmFusion(cfg)
        self.alarm_at = 0.0
        self._q: queue.Queue = queue.Queue(maxsize=8)        # ±4 s; proses suara macet -> potongan dibuang
        self._buf, self._muted = bytearray(), False
        self._halt = threading.Event()

    def _ready(self, error: str | None) -> None:
        self.state.update("mic", model_ok=error is None, error=error)

    def on_event(self, ev: dict) -> None:
        """Bus "event": alarm lain yang sudah berbunyi."""
        if ev["type"] in ("panic", "weapon", "hr_high", "help_call", "distress"):
            self.alarm_at = time.time()

    @property
    def active(self) -> bool:
        return self.mic.enabled and self.cfg.get("mic.sensitivity", "normal") != "mati"

    def _on_pcm(self, pcm: bytes, muted: bool) -> None:      # thread USB
        if not self.active:
            self._buf.clear()
            return
        self._buf += pcm
        self._muted = self._muted or muted
        while len(self._buf) >= CHUNK_BYTES:
            try:
                self._q.put_nowait((bytes(self._buf[:CHUNK_BYTES]), self._muted))
            except queue.Full:
                pass
            del self._buf[:CHUNK_BYTES]
            self._muted = muted

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        from ..vision.worker import WorkerError
        self.mic.add_listener(self._on_pcm)
        while not self._halt.is_set():
            try:
                pcm, muted = self._q.get(timeout=1)
            except queue.Empty:
                continue
            try:
                res = self.worker.process(pcm, muted, str(self.cfg.get("mic.sensitivity", "normal")))
                self._result(res)
            except WorkerError as e:                          # dicatat worker; dinyalakan lagi otomatis
                self.state.update("mic", model_ok=False, error=str(e))
            except Exception as e:
                log.exception("deteksi suara gagal")
                self.state.update("mic", error=str(e))
        self.worker.close()

    def _result(self, res: dict) -> None:
        if "level_db" in res:
            self.state.update("mic", level_db=res["level_db"], noise_db=res["noise_db"])
        if "score" in res:
            self.state.update("mic", score=res["score"], label=res["label"], word=res.get("word"), ms=res.get("ms"),
                              word_ok="word" in res, scored_at=time.time())
        hr = self.state.live_hr(HR_FRESH_S)
        bpm = hr["bpm"] if hr and hr.get("finger") and hr.get("bpm") else None
        for type_, data in self.fusion.update(res, time.time(), bpm, self.weapon_at(), self.alarm_at):
            log.info("suara: %s %s", type_, data)
            self.emit(type_, {k: v for k, v in data.items() if v is not None})
