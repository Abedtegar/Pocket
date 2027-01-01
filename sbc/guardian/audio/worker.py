"""Proses suara terpisah (pola vision/worker.py): model dan numpy tidak dimuat di proses utama."""
from __future__ import annotations

import logging
from pathlib import Path

from ..vision.worker import WorkerClient, serve

log = logging.getLogger(__name__)


class SoundWorker(WorkerClient):
    MODULE, NAME = "guardian.audio.worker", "suara"


def _build(cfg: dict, base_dir: Path):
    from .detector import SoundDetector, TimedDetector
    try:
        det = SoundDetector.load(cfg, base_dir)
    except Exception as e:
        log.error("deteksi suara tidak aktif: %s", e)
        return lambda *a: {"loud": False}, str(e)
    return TimedDetector(det).process, None


if __name__ == "__main__":
    serve(_build)
