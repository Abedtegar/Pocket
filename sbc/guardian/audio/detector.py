"""Deteksi teriakan / tangisan (YAMNet) dan kata "tolong" (model sendiri, opsional). Berjalan di proses suara.

Tiap potongan 0,5 s: saringan kekerasan suara dulu, model AI hanya bila lolos (docs/RANCANGAN_HP_ANAK_DAN_SUARA.md 4.4).
"""
from __future__ import annotations

import logging
import time
from collections import deque
from pathlib import Path

import numpy as np

from .mel import PATCH, RATE, log_mel

log = logging.getLogger(__name__)

CHUNK = RATE // 2                       # 0,5 s
FRAME = RATE // 50                      # 20 ms
CLASSES = {6: "teriakan", 7: "teriakan", 9: "teriakan", 10: "teriakan", 11: "teriakan", 33: "erangan",
           19: "tangisan", 20: "tangisan", 21: "tangisan", 22: "tangisan"}      # indeks YAMNet
WORD_CLASSES = ("lain", "teriak", "tolong")     # keluaran model/suara/tolong.onnx (model/suara/train_tolong.py)
SENSITIVITY = {                          # lonjakan dB, skor model, skor kata
    "normal": (10.0, 0.10, 0.80),
    "ramai": (15.0, 0.20, 0.90),
}


def _db(rms) -> np.ndarray:
    return 20 * np.log10(np.maximum(rms, 1e-5))


def _session(path: Path, threads: int):
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = threads
    opts.inter_op_num_threads = 1
    sess = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
    return lambda mel: sess.run(None, {"mel": mel})[0]


class SoundDetector:
    def __init__(self, cfg: dict, scream, word=None):
        """`scream(mel [N,96,64]) -> [N,521]`, `word(mel) -> [N,3]`."""
        self.cfg, self.scream, self.word = cfg, scream, word
        self.reset()

    @classmethod
    def load(cls, cfg: dict, base_dir: Path) -> "SoundDetector":
        def path(key):
            return (base_dir / cfg[key]).resolve() if cfg.get(key) else None
        main, word, threads = path("model"), path("word_model"), int(cfg.get("threads", 1))
        if main is None or not main.is_file():
            raise FileNotFoundError(f"model suara tidak ditemukan: {main}")
        has_word = word is not None and word.is_file()
        if not has_word:
            log.info("model kata 'tolong' belum ada (%s): hanya teriakan dan tangisan", word)
        return cls(cfg, _session(main, threads), _session(word, threads) if has_word else None)

    def reset(self) -> None:
        self._hist = np.zeros(PATCH + CHUNK, np.float32)
        self._levels: deque[np.ndarray] = deque(maxlen=60)      # 30 s
        self._votes: deque[bool] = deque(maxlen=3)
        self._words: list[float] = []
        self._word_hi = False
        self._t = 0.0                                           # detik suara sejak mulai
        self._open = 0

    def process(self, pcm: bytes, muted: bool, sensitivity: str) -> dict:
        x = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
        self._t += len(x) / RATE
        if muted:                                               # speaker vest sendiri yang berbunyi
            self._hist[:] = 0
            self._votes.clear()
            self._word_hi, self._open = False, 0
            return {"loud": False}
        jump, score_min, word_min = SENSITIVITY.get(sensitivity, SENSITIVITY["normal"])
        self._hist = np.concatenate([self._hist[len(x):], x])
        lv = _db(np.sqrt(np.mean(x[:len(x) // FRAME * FRAME].reshape(-1, FRAME) ** 2, axis=1)))
        noise = float(np.median(np.concatenate(self._levels))) if self._levels else float(np.median(lv))
        floor = max(noise + jump, float(self.cfg.get("min_db", -40)))
        # 200 ms; seperempat detik terakhir potongan sebelumnya ikut, supaya suara di batas potongan tidak terlewat
        near = np.concatenate([self._levels[-1][-12:], lv]) if self._levels else lv
        loud = int((near >= floor).sum()) >= 10
        self._levels.append(lv)
        # potongan sesudah lonjakan ikut diperiksa: teriakan pendek jatuh di dua jendela model
        self._open = 2 if loud else max(0, self._open - 1)
        out = {"loud": loud, "level_db": round(float(lv.max()), 1), "noise_db": round(noise, 1)}
        if not (loud or self._open):
            self._votes.append(False)
            self._word_hi = False
            return out

        # dua jendela 0,975 s berjarak 0,25 s yang berakhir di potongan ini
        ends = (len(self._hist) - CHUNK // 2, len(self._hist))
        mel = np.stack([log_mel(self._hist[e - PATCH:e]) for e in ends])
        scores = self.scream(mel).max(axis=0)
        best = max(CLASSES, key=lambda i: scores[i])
        out.update(score=round(float(scores[best]), 3), label=CLASSES[best])
        hit = scores[best] >= score_min
        if self.word is not None:
            w = self.word(mel)
            out.update(shout=round(float(w[:, 1:].sum(axis=1).max()), 3), word=round(float(w[:, 2].max()), 3))
            hit = hit or out["shout"] >= word_min
            out["help"] = self._count_words(w[:, 2] >= word_min)
        self._votes.append(bool(hit))
        if sum(self._votes) >= 2:
            self._votes.clear()
            out["scream"] = True
        return out

    def _count_words(self, hits) -> bool:
        """Satu kata lolos di beberapa jendela berturut-turut: dihitung sekali sampai skornya turun, atau bertahan >= 1,25 s
        (satu kata tidak mungkin selama itu berada di jendela 0,975 s, jadi itu kata berikutnya)."""
        for k, h in enumerate(hits):
            t = self._t - 0.25 * (1 - k)
            since = t - self._words[-1] if self._words else 99
            if h and since >= (1.25 if self._word_hi else 0.5):
                self._words.append(t)
            self._word_hi = bool(h)
        self._words = [t for t in self._words if self._t - t <= float(self.cfg.get("help_window_s", 5))]
        if len(self._words) >= int(self.cfg.get("help_count", 2)):
            self._words = []
            return True
        return False


class TimedDetector:
    """Dipakai proses suara: menambah lama hitung (ms) untuk Detail Perangkat."""

    def __init__(self, detector: SoundDetector):
        self.d = detector

    def process(self, *args) -> dict:
        t0 = time.perf_counter()
        res = self.d.process(*args)
        if "score" in res:
            res["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return res
