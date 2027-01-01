"""HP orang tua membantu YOLO lewat hotspot, supaya Orange Pi lebih dingin. Alarm tetap diputuskan vest.

OFF (vest penuh) -> TRIAL (vest tetap penuh, hasil HP hanya dinilai) -> ACTIVE (hasil HP dipakai, vest 0,5 fps sebagai pengawas).
Kembali ke OFF: HP putus, aplikasinya ditutup, baterai rendah, panas, diam/terlambat `timeout_s`, atau vest melihat benda tajam
yang tidak dilaporkan HP. Model di vest tidak pernah ditutup, jadi vest langsung bekerja penuh lagi.

Dipakai dari event loop (api/assist.py) dan thread vision (pipeline.py); semua keadaan dijaga satu kunci.
"""
from __future__ import annotations

import hashlib
import logging
import math
import queue
import threading
import time
from collections import deque
from pathlib import Path

from .preprocess import PreprocessConfig

log = logging.getLogger(__name__)
OFF, TRIAL, ACTIVE = "off", "trial", "active"
NEUTRAL = PreprocessConfig()
MAX_DETS = 50


def model_info(cfg) -> dict | None:
    """Model yang sama untuk HP: isi dikenali dari hash, jadi model baru di vest otomatis diunduh HP."""
    path = cfg.path(cfg.get("vision.model", "x"))
    names = list(cfg.get("vision.names") or [])
    if cfg.get("vision.backend", "onnx") != "onnx" or not path.is_file() or not names:
        return None
    return {"path": Path(path), "hash": hashlib.sha256(path.read_bytes()).hexdigest(), "size": path.stat().st_size, "names": names}


class PhoneAssist:
    def __init__(self, cfg, state, pre, clock=time.monotonic):
        self.cfg, self.state, self.pre, self.clock = cfg, state, pre, clock
        self.model = model_info(cfg)
        self.results: queue.SimpleQueue = queue.SimpleQueue()     # (jpeg, hasil) untuk thread vision
        self._lock = threading.Lock()
        self._name: str | None = None
        self.mode = OFF
        self._reason = ""
        self._pending: dict[int, tuple[bytes, float]] = {}
        self._seq = 0
        self._good = 0
        self._last_good = 0.0
        self._trial_at = 0.0
        self._blocked_until = 0.0
        self._seen: deque[float] = deque(maxlen=20)               # kapan HP melaporkan kandidat
        self._publish()

    def _get(self, key: str, default: float) -> float:
        return float(self.cfg.get(f"vision.assist.{key}", default))

    def _publish(self) -> None:
        self.state.update("vision", assist={"mode": self.mode, "name": self._name, "reason": self._reason})

    def _set(self, mode: str, reason: str = "") -> None:
        if (mode, reason) == (self.mode, self._reason):
            return
        if ACTIVE in (mode, self.mode) and mode != self.mode:
            log.info("YOLO sekarang dikerjakan %s%s", self._name if mode == ACTIVE else "vest", f" ({reason})" if reason else "")
        self.mode, self._reason = mode, reason
        if mode != ACTIVE:
            self._good = 0
            self._seen.clear()
        self._publish()

    # ---- syarat ----
    def unusable(self) -> str | None:
        """Sebab bantuan HP tidak bisa dipakai saat ini, atau None."""
        if not self.cfg.get("vision.enabled", True):
            return "deteksi dimatikan"
        if not self.cfg.get("vision.assist.enabled", True):
            return "dimatikan di pengaturan vest"
        if self.model is None:
            return "model di vest bukan ONNX atau namanya kosong"
        p = self.pre.config
        # HP tidak meniru pengolahan gambar OpenCV, jadi hasilnya tidak akan sama
        if p.enabled and PreprocessConfig.from_dict({"clahe_clip": NEUTRAL.clahe_clip}, p) != NEUTRAL:
            return "preset kamera memakai pengolahan gambar"
        return None

    # ---- event loop ----
    def attach(self, name: str) -> bool:
        with self._lock:
            if self._name is not None:
                return False
            self._name = name or "HP"
            self._pending.clear()
            self._set(TRIAL)
            self._last_good = self._trial_at = self.clock()
            self._publish()
            return True

    def detach(self, reason: str = "HP terputus") -> None:
        with self._lock:
            self._set(OFF, reason)
            self._name = None
            self._pending.clear()
            self._publish()

    def next_frame(self, jpeg: bytes | None) -> tuple[int, bytes] | None:
        """Frame berikutnya untuk HP; None selama HP masih mengerjakan yang sebelumnya."""
        now = self.clock()
        with self._lock:
            if jpeg is None or self._name is None or self.unusable() or now < self._blocked_until:
                return None
            self._pending = {s: p for s, p in self._pending.items() if now - p[1] < self._get("timeout_s", 3)}
            if self._pending:
                return None
            if self.mode == OFF:
                self._set(TRIAL)
                self._last_good = self._trial_at = now
            elif self.mode == TRIAL and now - self._trial_at > self._get("trial_max_s", 20):
                self._blocked_until = now + self._get("slow_retry_s", 600)      # jangan menguras baterai HP tanpa hasil
                self._set(OFF, "HP terlalu lambat")
                return None
            self._seq += 1
            self._pending[self._seq] = (jpeg, now)
            return self._seq, jpeg

    def result(self, msg: dict) -> None:
        """Jawaban HP: {"seq", "w", "h", "ms", "dets": [[kelas, conf, x1, y1, x2, y2], ...]}; rusak -> ValueError."""
        names, w, h = self.model["names"], int(msg["w"]), int(msg["h"])
        raw = msg["dets"]
        if not (0 < w <= 4096 and 0 < h <= 4096) or not isinstance(raw, list) or len(raw) > MAX_DETS:
            raise ValueError("hasil HP di luar batas")
        dets = []
        for c, conf, *box in raw:
            if not 0 <= int(c) < len(names) or not 0 <= conf <= 1 or len(box) != 4 or not all(math.isfinite(v) for v in box):
                raise ValueError("deteksi HP di luar batas")
            dets.append({"cls": int(c), "label": names[int(c)], "conf": round(float(conf), 3),
                         "box": [int(min(max(v, 0), w if i % 2 == 0 else h)) for i, v in enumerate(box)]})
        now = self.clock()
        with self._lock:
            jpeg, sent = self._pending.pop(int(msg["seq"]), (None, 0.0))
            if jpeg is None or self._name is None:
                return
            if now - sent > self._get("late_s", 1):
                self._good = 0                      # terlambat: dibuang, dan batas waktunya tetap berjalan
                return
            self._last_good = now
            self._good += 1
            targets = set(self.cfg.get("vision.classes") or [])
            if any(not targets or d["label"] in targets for d in dets):
                self._seen.append(now)
            if self.mode == TRIAL and self._good >= int(self._get("trial", 5)):
                self._set(ACTIVE)
            if self.mode == ACTIVE:
                self.results.put((jpeg, {"w": w, "h": h, "dets": dets, "ms": float(msg.get("ms") or 0), "total": (now - sent) * 1000}))

    # ---- thread vision ----
    def active(self) -> bool:
        """Diperiksa setiap putaran: HP yang diam tidak boleh membuat deteksi berhenti."""
        with self._lock:
            if self.mode == ACTIVE:
                why = self.unusable()
                if why or self.clock() - self._last_good > self._get("timeout_s", 3):
                    self._set(OFF, why or "HP tidak menjawab")
            return self.mode == ACTIVE

    def agrees(self, dets: list[dict]) -> bool:
        """Pengawas: benda tajam yang dilihat vest harus juga dilaporkan HP. Tidak -> vest penuh, HP diuji lagi nanti."""
        with self._lock:
            now = self.clock()
            if not dets or any(now - t < self._get("agree_s", 1.5) for t in self._seen):
                return True
            self._blocked_until = now + self._get("retry_s", 60)
            self._pending.clear()
            self._set(OFF, "HP tidak melihat benda yang dilihat vest")
            return False
