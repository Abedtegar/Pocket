"""Proses vision terpisah, supaya YOLO tidak berebut CPU (dan GIL) dengan web, alarm, dan tombol panic.

`WorkerClient` dipakai pipeline di proses utama; `main()` adalah isi proses anaknya:
    python -m guardian.vision.worker FD
Anak berprioritas rendah (`vision.nice`) dan hanya memakai core `vision.cpus`. Bila macet atau mati, proses utama
membunuh dan menyalakannya lagi; web tetap hidup. Anak berhenti sendiri saat pipa ditutup (proses utama berakhir).
Dijalankan sebagai subprocess biasa, bukan multiprocessing, agar tidak ikut memuat FastAPI dkk. (RAM).
"""
from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import time
from multiprocessing import Pipe
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

PKG_ROOT = Path(__file__).resolve().parents[2]


class WorkerError(RuntimeError):
    """Proses vision tidak tersedia (mati, macet, atau sedang menunggu dinyalakan ulang)."""


class WorkerClient:
    START_TIMEOUT_S = 90.0   # muat model saat boot di SBC yang sibuk bisa lama
    FRAME_TIMEOUT_S = 15.0
    RETRY_S = 5.0

    def __init__(self, vision_cfg: dict, base_dir: Path, on_ready: Callable[[str | None], None] | None = None):
        self.vision_cfg = vision_cfg
        self.base_dir = base_dir
        self.on_ready = on_ready  # dipanggil dengan pesan error model, atau None bila model siap
        self.proc: subprocess.Popen | None = None
        self._conn: Connection | None = None
        self._retry_at = 0.0
        self._last_error = ""

    def _recv(self, timeout: float):
        if not self._conn.poll(timeout):
            raise WorkerError(f"proses vision tidak menjawab {timeout:.0f} detik")
        return self._conn.recv()

    def _start(self) -> None:
        self._conn, child = Pipe()
        try:
            env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(PKG_ROOT), os.getenv("PYTHONPATH")]))}
            self.proc = subprocess.Popen([sys.executable, "-m", "guardian.vision.worker", str(child.fileno())],
                                         pass_fds=[child.fileno()], stdin=subprocess.DEVNULL, env=env)
        finally:
            child.close()
        self._conn.send({"vision": self.vision_cfg, "base_dir": str(self.base_dir),
                         "log_level": logging.getLogger().getEffectiveLevel()})
        error = self._recv(self.START_TIMEOUT_S)["model_error"]
        log.info("proses vision siap (pid %d)", self.proc.pid)
        if self.on_ready:
            self.on_ready(error)

    def process(self, jpeg: bytes, pre_cfg, opts: dict) -> dict | None:
        res = self._guard(lambda: self._exchange(jpeg, pre_cfg, opts))
        if isinstance(res, dict) and "error" in res:
            raise RuntimeError(res["error"])
        return res

    def warm(self) -> None:
        """Nyalakan proses dan muat model tanpa menunggu frame pertama."""
        self._guard(lambda: None)

    def _exchange(self, *args):
        self._conn.send(args)
        return self._recv(self.FRAME_TIMEOUT_S)

    def _guard(self, work):
        if self._conn is None and time.monotonic() < self._retry_at:
            raise WorkerError(self._last_error)
        try:
            if self._conn is None:
                self._start()
            return work()
        except (OSError, EOFError, WorkerError) as e:
            self._last_error = str(e) if isinstance(e, WorkerError) else "proses vision berhenti mendadak"
            log.error("%s; dinyalakan lagi dalam %.0f detik", self._last_error, self.RETRY_S)
            self.close(kill=True)
            self._retry_at = time.monotonic() + self.RETRY_S
            raise WorkerError(self._last_error) from e

    def close(self, kill: bool = False) -> None:
        conn, proc, self._conn, self.proc = self._conn, self.proc, None, None
        if conn is not None:
            conn.close()
        if proc is None:
            return
        try:
            if kill:
                proc.kill()
            proc.wait(3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _limit_self(cfg: dict) -> None:
    """Prioritas rendah + core terbatas. Dipanggil sebelum model dimuat agar thread ONNX mewarisinya."""
    try:
        os.nice(int(cfg.get("nice", 10) or 0))
        allowed = set(cfg.get("cpus") or []) & os.sched_getaffinity(0)
        if allowed:
            os.sched_setaffinity(0, allowed)
        # kalau RAM habis, kernel mengorbankan vision dulu, bukan web dan alarm
        Path("/proc/self/oom_score_adj").write_text("500")
    except (OSError, ValueError) as e:
        log.warning("batas CPU proses vision tidak terpasang: %s", e)


def main() -> None:
    conn = Connection(int(sys.argv[1]))
    # systemd/Ctrl+C mengirim sinyal ke semua proses; anak berhenti lewat pipa yang ditutup proses utama
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        init = conn.recv()
        cfg = init["vision"]
        logging.basicConfig(level=init["log_level"], format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
        _limit_self(cfg)
        import cv2
        from .detector import Detector
        from .processor import FrameProcessor
        cv2.setNumThreads(int(cfg.get("threads", 2)))
        detector, error = None, None
        try:
            detector = Detector(cfg, Path(init["base_dir"]))
        except Exception as e:
            log.error("detector tidak aktif: %s", e)
            error = str(e)
        proc = FrameProcessor(detector)
        conn.send({"model_error": error})
        while True:
            args = conn.recv()
            try:
                res = proc.process(*args)
            except Exception as e:
                log.exception("gagal memproses frame")
                res = {"error": str(e)}
            conn.send(res)
    except (EOFError, OSError):
        pass


if __name__ == "__main__":
    main()
