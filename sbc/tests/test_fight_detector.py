"""Model perkelahian: ingatan antar-gambar, jeda, pemanasan, model hilang, dan proses pekerjanya. Memakai model tiruan (merah = berkelahi)."""
import base64
import importlib.util
from pathlib import Path

import cv2
import numpy as np
import pytest

pytest.importorskip("onnxruntime")
from guardian.fight.detector import FightDetector, prepare  # noqa: E402
from guardian.fight.worker import FightWorker  # noqa: E402

# keluaran model/perkelahian/buat_tiruan.py, supaya test jalan tanpa paket onnx
TIRUAN = base64.b64decode(
    "CAgSBmd1aWRlbzqlAwofCgVpbWFnZRIDcmdiIhFHbG9iYWxBdmVyYWdlUG9vbAoZCgNyZ2IKBndlaWdodBIEcmVkNCIEQ29udgoUCgRyZWQ0EgNyZWQi"
    "B0ZsYXR0ZW4KGAoDcmVkCgdpbl9yYXRhEgNzdW0iA0FkZAoaCgNzdW0KBGhhbGYSCG91dF9yYXRhIgNNdWwKHAoIb3V0X3JhdGEKBWxpbWl0EgRvdmVy"
    "IgNTdWIKGAoEb3ZlcgoEZ2FpbhIFbG9naXQiA011bAoWCgVsb2dpdBIEcHJvYiIHU2lnbW9pZBIGdGlydWFuKiAIAQgDCAEIARABQgZ3ZWlnaHRKDAAA"
    "gD8AAAC/AAAAvyoOEAFCBGhhbGZKBAAAAD8qDxABQgVsaW1pdEoEmpmZPioOEAFCBGdhaW5KBAAAoEFaIQoFaW1hZ2USGAoWCAESEgoCCAEKAggDCgMI"
    "rAEKAwisAVoZCgdpbl9yYXRhEg4KDAgBEggKAggBCgIIAWIWCgRwcm9iEg4KDAgBEggKAggBCgIIAWIaCghvdXRfcmF0YRIOCgwIARIICgIIAQoCCAFC"
    "BAoAEA0=")


def jpeg(b, g, r, size=(240, 320)):
    return cv2.imencode(".jpg", np.full((*size, 3), (b, g, r), np.uint8))[1].tobytes()


RED, GRAY = jpeg(0, 0, 255), jpeg(90, 90, 90)


@pytest.fixture
def cfg(tmp_path):
    (tmp_path / "m.onnx").write_bytes(TIRUAN)
    return {"model": "m.onnx", "gap_s": 1, "warmup_s": 2, "threads": 1, "nice": 0, "cpus": []}


def test_copy_matches_generator(tmp_path):
    pytest.importorskip("onnx")
    path = Path(__file__).resolve().parents[2] / "model/perkelahian/buat_tiruan.py"
    spec = importlib.util.spec_from_file_location("buat_tiruan", path)
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    gen.main(tmp_path / "a.onnx")
    img, zero = prepare(RED), np.zeros((1, 1), np.float32)
    (tmp_path / "b.onnx").write_bytes(TIRUAN)
    a, b = (FightDetector({"model": f"{n}.onnx"}, tmp_path).sess.run(["prob"], {"image": img, "in_rata": zero})[0] for n in "ab")
    assert np.allclose(a, b)


def test_prepare_keeps_whole_image_in_rgb():
    img = np.zeros((240, 320, 3), np.uint8)
    img[:, :40] = (0, 0, 255)                               # BGR: tepi kiri merah
    img[:, -40:] = (255, 0, 0)                              # tepi kanan biru
    x = prepare(cv2.imencode(".jpg", img)[1].tobytes())
    assert x.shape == (1, 3, 172, 172) and x.dtype == np.float32 and 0 <= x.min() and x.max() <= 1
    assert x[0, 0, :, 5].mean() > 0.9 and x[0, 2, :, 5].mean() < 0.1
    assert x[0, 2, :, -5].mean() > 0.9 and x[0, 0, :, -5].mean() < 0.1
    for bad in (b"", b"rusak"):
        with pytest.raises(ValueError):
            prepare(bad)


def test_memory_gap_and_warmup(cfg, tmp_path):
    det = FightDetector(cfg, tmp_path)
    res = [det.process(RED, 100 + i / 5) for i in range(12)]
    assert res[0]["prob"] < res[1]["prob"] < res[2]["prob"] and res[2]["prob"] > 0.99      # ingatan ikut terbawa
    assert [r["warm"] for r in res] == [False] * 10 + [True] * 2
    assert res[0]["ms"] > 0
    after = det.process(GRAY, 102.4)["prob"]                # merah barusan masih teringat
    empty = det.process(GRAY, 103.5)                        # jeda 1,1 s: mulai dari nol lagi
    assert after > 0.5 > 0.01 > empty["prob"] and not empty["warm"]
    assert det.process(RED, 103.7)["prob"] == pytest.approx(res[0]["prob"], abs=0.01)
    assert not det.process(GRAY, 50.0)["warm"]              # waktu mundur = aliran baru


def test_bad_jpeg_does_not_break_stream(cfg, tmp_path):
    det = FightDetector(cfg, tmp_path)
    first = det.process(RED, 0.0)["prob"]
    with pytest.raises(ValueError):
        det.process(b"rusak", 0.2)
    assert det.process(RED, 0.4)["prob"] > first


def test_wrong_model_is_rejected(cfg, tmp_path):
    (tmp_path / "m.onnx").write_bytes(TIRUAN.replace(b"out_rata", b"xxx_rata"))
    with pytest.raises(ValueError, match="kontrak"):
        FightDetector(cfg, tmp_path)


def test_worker(cfg, tmp_path):
    ready = []
    w = FightWorker(cfg, tmp_path, ready.append)
    try:
        probs = [w.process(RED, i / 5)["prob"] for i in range(3)]
        assert ready == [None] and probs[0] < probs[2]
        with pytest.raises(RuntimeError, match="JPEG rusak"):
            w.process(b"rusak", 0.6)
        pid = w.proc.pid
        assert w.process(RED, 0.8)["prob"] > 0.99 and w.proc.pid == pid
    finally:
        w.close()


def test_worker_reports_missing_model(cfg, tmp_path):
    ready = []
    w = FightWorker({**cfg, "model": "tidak_ada.onnx"}, tmp_path, ready.append)
    try:
        with pytest.raises(RuntimeError, match="tidak ditemukan"):
            w.process(RED, 0.0)
        assert "tidak ditemukan" in ready[0] and w.proc.poll() is None      # prosesnya tetap hidup
    finally:
        w.close()
