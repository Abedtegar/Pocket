"""Proses model perkelahian (pola vision/worker.py): cv2 dan onnxruntime tidak dimuat di proses utama."""
from __future__ import annotations

import logging
from pathlib import Path

from ..vision.worker import WorkerClient, serve

log = logging.getLogger(__name__)


class FightWorker(WorkerClient):
    """`process(jpeg, t)` -> {"prob", "warm", "ms"}. Model bermasalah: `on_ready(pesan)`, lalu process() = RuntimeError(pesan)."""
    MODULE, NAME = "guardian.fight.worker", "perkelahian"


def _build(cfg: dict, base_dir: Path):
    import cv2
    from .detector import FightDetector
    cv2.setNumThreads(1)
    try:
        return FightDetector(cfg, base_dir).process, None
    except Exception as e:
        log.error("deteksi perkelahian tidak aktif: %s", e)
        error = str(e)
        return lambda *a: {"error": error}, error


if __name__ == "__main__":
    serve(_build)
