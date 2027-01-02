"""Proses vision terpisah: hasil sama, batas CPU terpasang, dan pulih bila mati atau macet."""
import os
import signal
import sys
import time

import cv2
import numpy as np
import pytest

from guardian.config import BASE_DIR, load_config
from guardian.vision.preprocess import PreprocessConfig
from guardian.vision.worker import WorkerClient, WorkerError

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="butuh Linux")
OPTS = {"detect": True, "conf": 0.45, "wake_conf": 0.25, "iou": 0.45, "targets": [], "view": True}
JPEG = cv2.imencode(".jpg", np.full((240, 320, 3), 90, np.uint8))[1].tobytes()


@pytest.fixture
def client():
    ready = []
    cfg = {**load_config().section("vision"), "cpus": [max(os.sched_getaffinity(0))]}
    c = WorkerClient(cfg, BASE_DIR, ready.append)
    c.ready = ready
    c.RETRY_S = 0.1
    yield c
    c.close()


def test_process_limits_and_recovery(client):
    pytest.importorskip("onnxruntime")
    client.warm()
    assert client.ready == [None]
    pid = client.proc.pid
    res = client.process(JPEG, PreprocessConfig.from_dict({"rotate": 90}), OPTS)
    assert (res["w"], res["h"], res["dets"]) == (320, 240, [])
    assert cv2.imdecode(np.frombuffer(res["jpeg"], np.uint8), 1).shape == (320, 240, 3)
    assert client.process(b"rusak", PreprocessConfig(), OPTS) is None
    tids = [int(t) for t in os.listdir(f"/proc/{pid}/task")]
    assert len(tids) > 1                                    # termasuk thread inferensi ONNX
    for tid in tids:
        assert os.getpriority(os.PRIO_PROCESS, tid) >= 10
        assert os.sched_getaffinity(tid) == set(client.vision_cfg["cpus"])

    os.kill(pid, signal.SIGKILL)
    with pytest.raises(WorkerError):
        client.process(JPEG, PreprocessConfig(), OPTS)
    with pytest.raises(WorkerError):                        # masih dalam jeda, tidak dinyalakan beruntun
        client.process(JPEG, PreprocessConfig(), OPTS)
    time.sleep(0.15)
    assert client.process(JPEG, PreprocessConfig(), OPTS)["dets"] == []
    assert client.proc.pid != pid

    client.FRAME_TIMEOUT_S = 0.3
    stuck = client.proc
    os.kill(stuck.pid, signal.SIGSTOP)                      # macet
    with pytest.raises(WorkerError, match="tidak menjawab"):
        client.process(JPEG, PreprocessConfig(), OPTS)
    assert stuck.poll() is not None                         # sudah dibunuh, tidak jadi zombie


def test_missing_model_still_processes_frames(client):
    client.vision_cfg["model"] = "tidak_ada.onnx"
    res = client.process(JPEG, PreprocessConfig(), OPTS)
    assert res["jpeg"] and res["dets"] == []
    assert "tidak ditemukan" in client.ready[0]


def test_worker_exits_when_parent_closes_pipe(client):
    client.vision_cfg["model"] = "tidak_ada.onnx"
    client.warm()
    proc = client.proc
    client._conn.close()
    client._conn = None
    assert proc.wait(5) == 0
    client.proc = None


def test_main_process_does_not_load_vision_libraries():
    """RAM: cv2/onnxruntime hanya dimuat di proses vision."""
    import subprocess
    code = ("import sys, guardian.__main__, guardian.vision.worker, guardian.audio.worker, guardian.fight.monitor, guardian.api.main;"
            "print([m for m in ('cv2', 'onnxruntime', 'guardian.audio.detector', 'guardian.fight.detector') if m in sys.modules])")
    assert subprocess.run([sys.executable, "-c", code], cwd=BASE_DIR, capture_output=True, text=True).stdout.strip() == "[]"
