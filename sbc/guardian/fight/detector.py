"""Model video perkelahian: satu gambar per panggilan, ingatannya dibawa dari gambar ke gambar.

Bentuk model ada di model/perkelahian/KONTRAK.md bagian 1. Ingatan ditemukan dari nama: `in_<nama>` <-> `out_<nama>`.
"""
from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np

from ..vision.detector import OnnxBackend

SIZE = 172
DTYPES = {"tensor(float)": np.float32, "tensor(float16)": np.float16, "tensor(int64)": np.int64,
          "tensor(int32)": np.int32, "tensor(bool)": np.bool_}


def prepare(jpeg: bytes) -> np.ndarray:
    """Seluruh gambar -> [1,3,172,172] RGB 0..1, tanpa dipotong. Dipakai juga saat melatih."""
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR) if jpeg else None
    if img is None:
        raise ValueError("JPEG rusak")
    img = cv2.resize(img, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(img[:, :, ::-1].transpose(2, 0, 1)[None], np.float32) / 255.0


class FightDetector:
    def __init__(self, cfg: dict, base_dir: Path):
        path = Path(base_dir) / cfg["model"]        # path mutlak tetap dipakai apa adanya
        if not path.is_file():
            raise FileNotFoundError(f"model perkelahian tidak ditemukan: {path}")
        self.sess = OnnxBackend(path, int(cfg.get("threads", 1))).sess
        ins = {i.name: i for i in self.sess.get_inputs()}
        outs = [o.name for o in self.sess.get_outputs()]
        memory = [n[3:] for n in ins if n.startswith("in_")]
        if set(ins) != {"image", *("in_" + n for n in memory)} or set(outs) != {"prob", *("out_" + n for n in memory)}:
            raise ValueError(f"model perkelahian tidak sesuai kontrak: {path}")
        self.zeros = {n: np.zeros(i.shape, DTYPES[i.type]) for n, i in ins.items() if n != "image"}
        self.outputs = ["prob"] + ["out_" + n for n in memory]
        self.gap_s, self.warmup_s = float(cfg.get("gap_s", 1)), float(cfg.get("warmup_s", 2))
        self.state, self.start, self.last = self.zeros, 0.0, None

    def process(self, jpeg: bytes, t: float) -> dict:
        t0 = time.perf_counter()
        image = prepare(jpeg)
        if self.last is None or not 0 <= t - self.last <= self.gap_s:
            self.state, self.start = self.zeros, t
        self.last = t
        prob, *state = self.sess.run(self.outputs, {"image": image, **self.state})
        self.state = {"in_" + n[4:]: v for n, v in zip(self.outputs[1:], state)}
        return {"prob": float(prob[0, 0]), "warm": t - self.start >= self.warmup_s,
                "ms": (time.perf_counter() - t0) * 1000}
