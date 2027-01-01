"""Log-mel 64 pita 125-7500 Hz persis seperti YAMNet (numpy saja). Dipakai model teriakan dan model "tolong".

HARUS tetap sama dengan yang dipakai saat melatih: model/suara/train_tolong.py mengimpor berkas ini.
"""
from __future__ import annotations

import numpy as np

RATE = 16000
WIN, HOP, FFT, BANDS = 400, 160, 512, 64    # 25 ms, 10 ms
FRAMES = 96                                 # satu potongan model = 0,96 s
PATCH = (FRAMES - 1) * HOP + WIN            # sampel yang dibutuhkan satu potongan (0,975 s)


def _mel(f):
    return 1127.0 * np.log1p(np.asarray(f, float) / 700.0)


def _bank() -> np.ndarray:
    bins = _mel(np.linspace(0, RATE / 2, FFT // 2 + 1))
    edges = np.linspace(_mel(125.0), _mel(7500.0), BANDS + 2)
    lo, mid, hi = edges[:-2], edges[1:-1], edges[2:]
    up, down = (bins[:, None] - lo) / (mid - lo), (hi - bins[:, None]) / (hi - mid)
    w = np.maximum(0, np.minimum(up, down))
    w[0] = 0
    return w.astype(np.float32)


BANK = _bank()
WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(WIN) / WIN)).astype(np.float32)


def log_mel(x: np.ndarray) -> np.ndarray:
    """float32 -1..1 -> [frame, 64]."""
    n = 1 + (len(x) - WIN) // HOP
    frames = x[np.arange(WIN) + HOP * np.arange(n)[:, None]] * WINDOW
    return np.log(np.abs(np.fft.rfft(frames, FFT)).astype(np.float32) @ BANK + 0.001)
