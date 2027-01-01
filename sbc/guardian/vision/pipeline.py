"""Thread vision: frame terbaru -> decode -> preprocess -> YOLO -> NMS -> temporal.

Selalu memproses frame TERBARU (bukan antrean) agar latensi tidak menumpuk.
Menyimpan JPEG processed beranotasi untuk view "processed" dan snapshot event; encode JPEG hanya
dikerjakan bila ada yang menonton (latest() dipanggil dalam VIEW_TIMEOUT_S terakhir) atau ada deteksi.
Preview raw TIDAK lewat sini (langsung dari StreamReader agar tidak tertahan inferensi); kotak deteksi
dikirim terpisah lewat on_dets (koordinat frame raw) untuk digambar di browser.

Rem termal: bila suhu CPU >= vision.thermal.hot_c, fps vision diturunkan ke vision.thermal.min_fps
sampai suhu <= vision.thermal.cool_c (histeresis).
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

import cv2
import numpy as np

from ..sysinfo import cpu_temp_c
from .detector import Detector, draw_detections
from .preprocess import Preprocessor
from .temporal import TemporalFilter

log = logging.getLogger(__name__)


VIEW_TIMEOUT_S = 3.0
DETS_STALE_S = 3.0  # tanpa frame baru selama ini, deteksi terakhir dianggap tidak berlaku
THERMAL_CHECK_S = 5.0


class ThermalGovernor:
    """Batas fps vision berdasarkan suhu CPU dengan histeresis."""

    def __init__(self, read_temp: Callable[[], float | None] = cpu_temp_c):
        self.read_temp = read_temp
        self.throttled = False
        self.temp: float | None = None
        self._next = 0.0

    def max_fps(self, cfg, base_fps: float, now: float) -> float:
        if not cfg.get("vision.thermal.enabled", True):
            self.throttled = False
            return base_fps
        if now >= self._next:
            self._next = now + THERMAL_CHECK_S
            self.temp = self.read_temp()
            hot = float(cfg.get("vision.thermal.hot_c", 75))
            cool = float(cfg.get("vision.thermal.cool_c", 68))
            if self.temp is not None:
                if not self.throttled and self.temp >= hot:
                    self.throttled = True
                    log.warning("CPU %.1f °C >= %.0f °C: vision diturunkan ke %s fps", self.temp, hot,
                                cfg.get("vision.thermal.min_fps", 1.5))
                elif self.throttled and self.temp <= cool:
                    self.throttled = False
                    log.info("CPU %.1f °C <= %.0f °C: vision kembali %s fps", self.temp, cool, base_fps)
        if self.throttled:
            return min(base_fps, float(cfg.get("vision.thermal.min_fps", 1.5)))
        return base_fps


class VisionPipeline(threading.Thread):
    def __init__(self, cfg, state, reader, preprocessor: Preprocessor, detector: Detector | None,
                 on_trigger: Callable[[dict, bytes], None],
                 on_dets: Callable[[dict], None] | None = None):
        super().__init__(name="vision", daemon=True)
        self.cfg = cfg
        self.state = state
        self.reader = reader
        self.pre = preprocessor
        self.detector = detector
        self.on_trigger = on_trigger
        self.on_dets = on_dets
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
        self._last_view = 0.0  # monotonic; terakhir kali ada yang mengambil JPEG
        self.thermal = ThermalGovernor()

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
        while not self._stop.is_set():
            jpeg, ts, seq = self.reader.wait_new(last_seq, timeout=1.0)
            self._expire_dets(time.monotonic())
            if jpeg is None or seq == last_seq:
                continue
            max_fps = self.thermal.max_fps(self.cfg, float(self.cfg.get("vision.max_fps", 5) or 5),
                                           time.monotonic())
            wait = (1.0 / max_fps) - (time.perf_counter() - last_t)
            if wait > 0:
                if self._stop.wait(wait):
                    break
                jpeg, ts, seq = self.reader.latest()
            last_seq = seq
            last_t = time.perf_counter()
            if self._paused.is_set():
                # saat merekam dataset: tidak decode/deteksi, cukup teruskan JPEG mentah untuk pratinjau
                self._store(jpeg, jpeg)
                self._clear_dets()
                continue
            try:
                self._process(jpeg)
            except Exception as e:
                log.exception("pipeline gagal memproses frame")
                self.state.update("vision", error=str(e))

    def _process(self, jpeg: bytes) -> None:
        t0 = time.perf_counter()
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return
        t1 = time.perf_counter()
        pre_cfg = self.pre.config
        proc = self.pre.apply(img)
        t2 = time.perf_counter()
        lat = {"decode": (t1 - t0) * 1000, "preprocess": (t2 - t1) * 1000}
        dets: list[dict] = []
        targets = set(self.cfg.get("vision.classes", []) or [])
        if self.detector is not None and self.cfg.get("vision.enabled", True):
            conf = float(self.cfg.get("vision.conf", 0.45))
            iou = float(self.cfg.get("vision.iou", 0.45))
            dets, t = self.detector.detect(proc, conf, iou)
            lat.update(t)
            n, m = int(self.cfg.get("vision.temporal_n", 3)), int(self.cfg.get("vision.temporal_m", 5))
            if (n, m) != (self._temporal.n, self._temporal.m):
                self._temporal = TemporalFilter(n, m)
            passed, best = self._temporal.update(dets, targets, conf)
        else:
            passed, best = False, None
        t3 = time.perf_counter()
        lat["total"] = (t3 - t0) * 1000

        # anotasi + encode JPEG: hanya bila ada penonton, ada deteksi, atau dibutuhkan snapshot event
        viewing = time.monotonic() - self._last_view < VIEW_TIMEOUT_S
        if viewing or dets or passed:
            proc_vis = draw_detections(proc.copy(), dets, targets) if dets else proc
            ok, proc_buf = cv2.imencode(".jpg", proc_vis, [cv2.IMWRITE_JPEG_QUALITY, 80])
            proc_bytes = proc_buf.tobytes() if ok else None
        else:
            proc_bytes = None  # tak ada penonton: lewati encode (hemat CPU)
        self._store(jpeg, proc_bytes)
        h, w = img.shape[:2]
        self._send_dets([dict(d, box=self.pre.box_to_raw(d["box"], w, h, pre_cfg)) for d in dets], w, h, targets)

        now = time.time()
        if self._last_done:
            inst = 1.0 / max(1e-3, now - self._last_done)
            self._fps = inst if self._fps == 0 else 0.8 * self._fps + 0.2 * inst
        self._last_done = now
        self.state.update("vision", fps=round(self._fps, 2), thermal_throttled=self.thermal.throttled,
                          latency_ms={k: round(v, 1) for k, v in lat.items()},
                          detections=dets[:10], error=None)
        self._dets_at = time.monotonic()
        if passed and best is not None and proc_bytes:
            self.on_trigger(best, proc_bytes)
