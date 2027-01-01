"""HP (pengelola, pemantau, atau HP anak) membantu YOLO lewat hotspot, supaya Orange Pi lebih dingin. Alarm tetap diputuskan vest.

OFF (vest penuh) -> TRIAL (vest tetap penuh, hasil HP hanya dinilai) -> ACTIVE (hasil HP dipakai, vest 0,5 fps sebagai pengawas).
Kembali ke OFF: HP putus, aplikasinya ditutup, baterai rendah, panas, diam/terlambat `timeout_s`, atau vest melihat benda tajam
yang tidak dilaporkan HP. Model di vest tidak pernah ditutup, jadi vest langsung bekerja penuh lagi.

Semua HP yang siap tetap tersambung, tetapi hanya satu yang dipakai: pilihan pengelola, lalu HP anak, lalu yang lebih dulu tersambung.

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

from ..devices import CHILD
from .preprocess import PreprocessConfig

log = logging.getLogger(__name__)
OFF, TRIAL, ACTIVE = "off", "trial", "active"
NEUTRAL = PreprocessConfig()
MAX_DETS = 50
PREFER_KEY = "assist_prefer"     # setting DB
SPEEDS = {"hemat": (2, 1), "seimbang": (3, 2), "cepat": (5, 4)}     # frame per detik dari vest, thread di HP
# when: open = aplikasi terbuka, always = juga saat layar mati, charging = hanya saat dicas. Baterai (%) dan suhu (°C) diperiksa HP
DEFAULTS = {"on": True, "speed": "seimbang", "when": "open", "battery": 20, "heat": 43}
CHILD_DEFAULTS = {**DEFAULTS, "when": "always", "battery": 50}       # sisa baterai HP anak untuk panggilan darurat


def settings_for(id_: str | None, saved: dict | None) -> dict:
    return {**(CHILD_DEFAULTS if id_ == CHILD else DEFAULTS), **(saved or {})}


def for_phone(settings: dict) -> dict:
    """Bagian yang dijalankan HP; HARUS cocok dengan AssistSettings di AssistClient.kt."""
    return {"threads": SPEEDS[settings["speed"]][1], **{k: settings[k] for k in ("on", "when", "battery", "heat")}}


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
        self.prefer: str | None = None                            # id HP pilihan pengelola; None = otomatis
        self.notes: dict[str, str] = {}                           # id -> sebab HP itu terakhir berhenti
        self._phones: dict[object, tuple[str, str]] = {}          # sambungan -> (id, nama), urut tersambung
        self.current: object | None = None                        # sambungan yang sedang dipakai
        self._blocked: dict[str, float] = {}                      # id -> tidak dipakai sampai
        self.mode = OFF
        self._reason = ""
        self._pending: dict[int, tuple[bytes, float]] = {}
        self._seq = 0
        self._good = 0
        self._last_good = 0.0
        self._trial_at = 0.0
        self._seen: deque[float] = deque(maxlen=20)               # kapan HP melaporkan kandidat
        self._publish()

    def _get(self, key: str, default: float) -> float:
        return float(self.cfg.get(f"vision.assist.{key}", default))

    def _publish(self) -> None:
        self.state.update("vision", assist={"mode": self.mode, "name": self._phones.get(self.current, (None, None))[1],
                                            "reason": self._reason})

    def _set(self, mode: str, reason: str = "") -> None:
        if (mode, reason) == (self.mode, self._reason):
            return
        if ACTIVE in (mode, self.mode) and mode != self.mode:
            log.info("YOLO sekarang dikerjakan %s%s", self._phones[self.current][1] if mode == ACTIVE else "vest",
                     f" ({reason})" if reason else "")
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
    def attach(self, conn, id_: str, name: str) -> None:
        """HP siap membantu. Sambungan lama HP yang sama (sudah hilang tanpa kabar) digantikan."""
        with self._lock:
            for c in [c for c, phone in self._phones.items() if phone[0] == id_]:
                del self._phones[c]
                if c is self.current:
                    self._stop_using("HP menyambung ulang")
            self._phones[conn] = (id_, name or "HP")
            self.notes.pop(id_, None)

    def detach(self, conn, reason: str = "HP terputus") -> None:
        with self._lock:
            phone = self._phones.pop(conn, None)
            if phone:
                self.notes[phone[0]] = reason
            if conn is self.current:
                self._stop_using(reason)

    def unblock(self, id_: str) -> None:
        """Pengaturan HP ini baru diganti: coba lagi sekarang."""
        with self._lock:
            self._blocked.pop(id_, None)
            self.notes.pop(id_, None)

    def state_of(self, id_: str) -> str:
        """active | trial | ready (menunggu giliran) | off"""
        with self._lock:
            if self._phones.get(self.current, (None,))[0] == id_ and self.mode != OFF:
                return self.mode
            return "ready" if any(p[0] == id_ for p in self._phones.values()) and id_ not in self._blocked else OFF

    def _stop_using(self, reason: str) -> None:
        self.current = None
        self._pending.clear()
        self._set(OFF, reason)
        self._publish()

    def _block(self, seconds: float, reason: str) -> None:
        if self.current in self._phones:
            id_ = self._phones[self.current][0]
            self._blocked[id_] = self.clock() + seconds
            self.notes[id_] = reason
        self._stop_using(reason)

    def _choose(self, now: float) -> None:
        self._blocked = {i: t for i, t in self._blocked.items() if t > now}
        ready = [c for c, phone in self._phones.items() if phone[0] not in self._blocked]
        best = min(ready, key=lambda c: (self._phones[c][0] != self.prefer, self._phones[c][0] != CHILD), default=None)
        if best is None or best is self.current:
            return
        self.current = best
        self._pending.clear()
        self.notes.pop(self._phones[best][0], None)
        self._good = 0
        self._set(TRIAL)
        self._last_good = self._trial_at = now
        self._publish()

    def next_frame(self, conn, jpeg: bytes | None) -> tuple[int, bytes] | None:
        """Frame berikutnya untuk HP ini; None bila HP lain yang dipakai atau HP masih mengerjakan yang sebelumnya."""
        now = self.clock()
        with self._lock:
            if jpeg is None or self.unusable():
                return None
            self._choose(now)
            if conn is not self.current:
                return None
            self._pending = {s: p for s, p in self._pending.items() if now - p[1] < self._get("timeout_s", 3)}
            if self._pending:
                return None
            if self.mode == OFF:
                self._set(TRIAL)
                self._last_good = self._trial_at = now
            elif self.mode == TRIAL and now - self._trial_at > self._get("trial_max_s", 20):
                self._block(self._get("slow_retry_s", 600), "HP terlalu lambat")     # jangan menguras baterai HP tanpa hasil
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
            if jpeg is None or self.current is None:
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
            self._block(self._get("retry_s", 60), "HP tidak melihat benda yang dilihat vest")
            return False
