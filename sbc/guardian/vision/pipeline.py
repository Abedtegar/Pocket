"""Thread vision: frame terbaru -> proses vision (decode, preprocess, YOLO) -> temporal -> state, web, event.

Selalu memproses frame TERBARU (bukan antrean) agar latensi tidak menumpuk. Kerja berat dikerjakan proses
terpisah (worker.py); thread ini hanya mengatur tempo dan menyebarkan hasilnya.
JPEG processed beranotasi hanya dibuat bila ada yang menonton (latest() dipanggil dalam VIEW_TIMEOUT_S terakhir)
atau ada deteksi. Preview raw TIDAK lewat sini (langsung dari UsbCamera agar tidak tertahan inferensi); kotak
deteksi dikirim terpisah lewat on_dets (koordinat frame raw) untuk digambar di browser.

Tempo: fps adaptif (AdaptiveRate), lalu dibatasi rem termal bertahap (ThermalGovernor). Selama HP orang tua membantu
(assist.py), hasil HP masuk lewat jalur yang sama dan vest hanya mengawasi dengan `vision.assist.vest_fps`.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable

from ..sysinfo import cpu_temp_c
from .preprocess import Preprocessor
from .temporal import TemporalFilter
from .worker import WorkerError

log = logging.getLogger(__name__)


VIEW_TIMEOUT_S = 3.0
DETS_STALE_S = 3.0  # tanpa frame baru selama ini, deteksi terakhir dianggap tidak berlaku
THERMAL_CHECK_S = 5.0


class ThermalGovernor:
    """Rem termal bertahap: fps penuh sampai cool_c, turun lurus ke min_fps di hot_c.

    `level` 0 (dingin) .. 1 (panas penuh) juga dipakai untuk menurunkan fps preview web.
    """

    def __init__(self, read_temp: Callable[[], float | None] = cpu_temp_c):
        self.read_temp = read_temp
        self.level = 0.0
        self.throttled = False
        self.temp: float | None = None
        self._next = 0.0

    def max_fps(self, cfg, base_fps: float, now: float) -> float:
        if not cfg.get("vision.thermal.enabled", True):
            self.level, self.throttled = 0.0, False
            return base_fps
        if now >= self._next:
            self._next = now + THERMAL_CHECK_S
            self.temp = self.read_temp()
            cool = float(cfg.get("vision.thermal.cool_c", 68))
            hot = max(cool + 1, float(cfg.get("vision.thermal.hot_c", 78)))
            if self.temp is not None:
                self.level = min(1.0, max(0.0, (self.temp - cool) / (hot - cool)))
                # tanda "diperlambat" untuk web dan log; jeda 0..0,3 supaya tidak berkedip
                if not self.throttled and self.level >= 0.3:
                    self.throttled = True
                    log.warning("CPU %.1f °C: vision diperlambat bertahap", self.temp)
                elif self.throttled and self.level == 0:
                    self.throttled = False
                    log.info("CPU %.1f °C: vision kembali normal", self.temp)
        low = min(base_fps, float(cfg.get("vision.thermal.min_fps", 1)))
        return base_fps - (base_fps - low) * self.level


class AdaptiveRate:
    """idle_fps saat tidak ada apa-apa; fps penuh selama hold_s sejak kandidat benda tajam terakhir."""

    def __init__(self) -> None:
        self._until = 0.0
        self.active = True

    def saw_candidate(self, cfg, now: float) -> None:
        self._until = now + float(cfg.get("vision.adaptive.hold_s", 10))

    def fps(self, cfg, max_fps: float, now: float) -> float:
        self.active = not cfg.get("vision.adaptive.enabled", False) or now < self._until
        return max_fps if self.active else min(max_fps, float(cfg.get("vision.adaptive.idle_fps", 1.5)))


class VisionPipeline(threading.Thread):
    def __init__(self, cfg, state, reader, preprocessor: Preprocessor, processor,
                 on_trigger: Callable[[dict, bytes], None],
                 on_dets: Callable[[dict], None] | None = None, assist=None):
        super().__init__(name="vision", daemon=True)
        self.cfg = cfg
        self.state = state
        self.reader = reader
        self.pre = preprocessor
        self.processor = processor  # FrameProcessor atau WorkerClient (process + close)
        self.on_trigger = on_trigger
        self.on_dets = on_dets
        self.assist = assist        # PhoneAssist
        self._dets_shown = False  # terakhir kali mengirim kotak non-kosong (agar kotak dihapus sekali)
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._cond = threading.Condition()
        self._raw_jpeg: bytes | None = None
        self._proc_jpeg: bytes | None = None
        self._out_seq = 0
        self._temporal = TemporalFilter(cfg.get("vision.temporal_n", 3), cfg.get("vision.temporal_m", 5))
        self._fps = 0.0
        self._last_done = 0.0
        self._dets_at: float | None = None  # monotonic; hasil deteksi terakhir yang masih tercatat di state
        self.candidate_at = 0.0  # time.time(); kandidat benda tajam terakhir (dipakai alarm suara)
        self._last_view = 0.0  # monotonic; terakhir kali ada yang mengambil JPEG
        self.thermal = ThermalGovernor()
        self.rate = AdaptiveRate()

    # ---- kontrol ----
    def stop(self) -> None:
        self._stop.set()

    def pause(self, paused: bool) -> None:
        if paused:
            self._paused.set()
        else:
            self._paused.clear()
            self._temporal.reset()
        self.state.update("vision", paused=paused)

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def latest(self, view: str = "processed") -> tuple[bytes | None, int]:
        self._last_view = time.monotonic()
        with self._cond:
            return (self._proc_jpeg if view == "processed" else self._raw_jpeg), self._out_seq

    def _store(self, raw: bytes | None, proc: bytes | None) -> None:
        with self._cond:
            self._raw_jpeg, self._proc_jpeg = raw, proc
            self._out_seq += 1
            self._cond.notify_all()

    def _send_dets(self, dets: list[dict], w: int, h: int, targets: set[str]) -> None:
        """Kirim kotak deteksi (koordinat raw) ke penonton; frame tanpa deteksi dikirim sekali saja."""
        if self.on_dets is None or (not dets and not self._dets_shown):
            return
        self._dets_shown = bool(dets)
        try:
            self.on_dets({"w": w, "h": h, "t": time.time(), "dets": [
                {"label": d["label"], "conf": round(float(d["conf"]), 2), "box": d["box"],
                 "hot": not targets or d["label"] in targets} for d in dets[:10]]})
        except Exception:
            log.exception("on_dets gagal")

    def _clear_dets(self) -> None:
        """Hapus deteksi terakhir (state, kotak di web, riwayat temporal) saat tak ada lagi frame yang mendukungnya."""
        self._dets_at = None
        self._temporal.reset()
        self.state.update("vision", detections=[])
        self._send_dets([], 0, 0, set())

    def _expire_dets(self, now: float) -> None:
        if self._dets_at is not None and now - self._dets_at > DETS_STALE_S:
            self._clear_dets()

    # ---- loop ----
    def run(self) -> None:
        last_seq = -1
        last_t = 0.0
        if hasattr(self.processor, "warm"):
            try:
                self.processor.warm()
            except WorkerError as e:
                self.state.update("vision", error=str(e))
        while not self._stop.is_set():
            jpeg, ts, seq = self.reader.wait_new(last_seq, timeout=1.0)
            self._expire_dets(time.monotonic())
            if jpeg is None or seq == last_seq:
                continue
            waited = self._wait_turn(last_t)
            if self._stop.is_set():
                break
            if waited:
                jpeg, ts, seq = self.reader.latest()
            last_seq = seq
            last_t = time.perf_counter()
            if self._paused.is_set():
                # saat merekam dataset: tidak decode/deteksi, cukup teruskan JPEG mentah untuk pratinjau
                self._store(jpeg, jpeg)
                self._clear_dets()
                continue
            try:
                self._process(jpeg, watching=self.assist is not None and self.assist.active())
            except WorkerError as e:  # sudah dicatat worker.py; tunggu dinyalakan ulang
                self.state.update("vision", error=str(e), fps=0.0)
                self._stop.wait(1.0)
            except Exception as e:
                log.exception("pipeline gagal memproses frame")
                self.state.update("vision", error=str(e))

        if hasattr(self.processor, "close"):
            self.processor.close()

    def _target_fps(self) -> float:
        now = time.monotonic()
        base = self.rate.fps(self.cfg, float(self.cfg.get("vision.max_fps", 5) or 5), now)
        fps = max(0.1, self.thermal.max_fps(self.cfg, base, now))
        if self.assist is not None and self.assist.active():
            fps = min(fps, max(0.1, float(self.cfg.get("vision.assist.vest_fps", 0.5))))
        self.state.update("vision", thermal_throttled=self.thermal.throttled, thermal_level=self.thermal.level,
                          saving=not self.rate.active)
        return fps

    def _wait_turn(self, last_t: float) -> bool:
        """Tunggu giliran frame berikutnya sambil mengolah hasil dari HP. False = tidak perlu menunggu."""
        waited = False
        while not self._stop.is_set():
            wait = 1.0 / self._target_fps() - (time.perf_counter() - last_t)
            if wait <= 0:
                break
            waited = True
            if self.assist is None:
                self._stop.wait(wait)
                continue
            try:        # potongan pendek: begitu HP hilang, vest langsung kembali ke tempo penuh
                jpeg, phone = self.assist.results.get(timeout=min(wait, 0.2))
            except queue.Empty:
                self._expire_dets(time.monotonic())
                continue
            if self._paused.is_set():
                continue
            try:
                self._process(jpeg, phone=phone)
            except WorkerError as e:
                self.state.update("vision", error=str(e))
            except Exception:
                log.exception("hasil deteksi dari HP gagal diolah")
        return waited

    def _process(self, jpeg: bytes, phone: dict | None = None, watching: bool = False) -> None:
        """phone: hasil YOLO dari HP untuk frame ini. watching: HP sedang membantu, vest hanya mencocokkan."""
        pre_cfg = self.pre.config
        targets = set(self.cfg.get("vision.classes", []) or [])
        conf = float(self.cfg.get("vision.conf", 0.45))
        detect = bool(self.cfg.get("vision.enabled", True))
        adaptive = self.cfg.get("vision.adaptive.enabled", False)
        viewed = time.monotonic() - self._last_view < VIEW_TIMEOUT_S
        if phone and not phone["dets"] and not viewed:      # tidak ada yang perlu digambar: proses vision tidak dibangunkan
            res = {"w": phone["w"], "h": phone["h"], "lat": {}, "dets": [], "candidate": False, "jpeg": None}
        else:
            opts = {"detect": detect, "conf": conf, "iou": float(self.cfg.get("vision.iou", 0.45)),
                    "wake_conf": float(self.cfg.get("vision.adaptive.wake_conf", 0.25)) if adaptive else conf,
                    "targets": sorted(targets), "view": viewed}
            res = self.processor.process(jpeg, pre_cfg, {**opts, "given": phone["dets"]} if phone else opts)
        if res is None:
            return
        if phone:
            res["lat"] = {"hp": phone["ms"], "total": phone["total"]}
        dets = res["dets"]
        if watching and self.assist.agrees([d for d in dets if not targets or d["label"] in targets]):
            return
        if res["candidate"]:
            self.candidate_at = time.time()
            self.rate.saw_candidate(self.cfg, time.monotonic())
        passed, best = False, None
        if detect:
            n, m = int(self.cfg.get("vision.temporal_n", 3)), int(self.cfg.get("vision.temporal_m", 5))
            if (n, m) != (self._temporal.n, self._temporal.m):
                self._temporal = TemporalFilter(n, m)
            passed, best = self._temporal.update(dets, targets, conf)
        self._store(jpeg, res["jpeg"])
        w, h = res["w"], res["h"]
        self._send_dets([dict(d, box=self.pre.box_to_raw(d["box"], w, h, pre_cfg)) for d in dets], w, h, targets)

        now = time.time()
        if self._last_done:
            inst = 1.0 / max(1e-3, now - self._last_done)
            self._fps = inst if self._fps == 0 else 0.8 * self._fps + 0.2 * inst
        self._last_done = now
        self.state.update("vision", fps=round(self._fps, 2),
                          latency_ms={k: round(v, 1) for k, v in res["lat"].items()},
                          detections=dets[:10], error=None)
        self._dets_at = time.monotonic()
        if passed and best is not None and res["jpeg"]:
            self.on_trigger(best, res["jpeg"])
