import time

import numpy as np
import pytest

from guardian.vision.detector import letterbox, nms, postprocess
from guardian.vision.preprocess import PreprocessConfig, Preprocessor
from guardian.vision.processor import FrameProcessor
from guardian.vision.temporal import TemporalFilter
from guardian.vision.camera_presets import validate_sensor


def test_letterbox_shape_and_pad():
    img = np.zeros((240, 320, 3), np.uint8)
    out, r, (px, py) = letterbox(img, 320)
    assert out.shape == (320, 320, 3)
    assert r == pytest.approx(1.0)
    assert px == 0 and py == 40


def test_nms_suppresses_overlap():
    boxes = np.array([[0, 0, 10, 10], [1, 1, 10, 10], [50, 50, 60, 60]], float)
    scores = np.array([0.9, 0.8, 0.7])
    assert sorted(nms(boxes, scores, 0.5)) == [0, 2]


def test_postprocess_scales_back():
    # satu kotak di tengah input 320 (frame 320x240 -> pad y 40)
    pred = np.zeros((1, 3, 7), np.float32)
    pred[0, 0] = [160, 160, 40, 40, 0.9, 0.1, 0.95]   # kelas 1
    pred[0, 1] = [160, 160, 42, 42, 0.8, 0.1, 0.90]   # duplikat -> NMS
    pred[0, 2] = [10, 10, 5, 5, 0.1, 0.9, 0.1]        # obj rendah -> dibuang
    dets = postprocess(pred, 0.45, 0.45, 1.0, (0, 40), (240, 320), ["a", "knife"])
    assert len(dets) == 1
    d = dets[0]
    assert d["label"] == "knife"
    assert d["box"] == [140, 100, 180, 140]


def test_preprocess_identity_and_ops():
    img = np.full((240, 320, 3), 100, np.uint8)
    p = Preprocessor(PreprocessConfig())
    assert np.array_equal(p.apply(img), img)
    p.set_config(PreprocessConfig.from_dict({"brightness": 20, "rotate": 90, "clahe": True, "sharpen": 0.5}))
    out = p.apply(img)
    assert out.shape == (320, 240, 3)
    p.set_config(PreprocessConfig.from_dict({"roi": [0.5, 0.5, 0.5, 0.5]}))
    assert p.apply(img).shape == (120, 160, 3)


def test_preprocess_validation():
    c = PreprocessConfig.from_dict({"contrast": 9, "gamma": 0.1})
    assert c.contrast == 2.0 and c.gamma == 0.5
    with pytest.raises(ValueError):
        PreprocessConfig.from_dict({"rotate": 45})
    assert PreprocessConfig.from_dict({"roi": None}).is_geometric_identity


def test_temporal_n_of_m():
    tf = TemporalFilter(3, 5)
    hit = [{"label": "knife", "conf": 0.8, "box": [0, 0, 1, 1]}]
    results = [tf.update(d, {"knife"}, 0.5)[0] for d in (hit, [], hit, [], hit)]
    assert results == [False, False, False, False, True]
    tf.reset()
    assert tf.update(hit, {"knife"}, 0.9)[0] is False  # conf di bawah ambang


def test_validate_sensor():
    ok, err = validate_sensor({"brightness": 1, "quality": 99, "framesize": "vga", "vflip": True, "x": 1})
    assert ok == {"brightness": 1, "framesize": "VGA", "vflip": 1}
    assert set(err) == {"quality", "x"}


class _Cfg(dict):
    def get(self, key, default=None):
        return super().get(key, default)


def test_thermal_governor_slows_down_gradually():
    from guardian.vision.pipeline import THERMAL_CHECK_S, ThermalGovernor
    temps = iter([60, 73, 69, 85, 68, None])
    gov = ThermalGovernor(read_temp=lambda: next(temps))
    cfg = _Cfg({"vision.thermal.hot_c": 78, "vision.thermal.cool_c": 68, "vision.thermal.min_fps": 1})
    out = []
    for i in range(6):
        out.append((gov.max_fps(cfg, 3.0, i * THERMAL_CHECK_S), gov.throttled))
    assert [round(f, 2) for f, _ in out] == [3.0, 2.0, 2.8, 1.0, 3.0, 3.0]
    assert [t for _, t in out] == [False, True, True, True, False, False]
    assert gov.max_fps(cfg, 0.5, 5 * THERMAL_CHECK_S) == 0.5  # min_fps tidak pernah menaikkan fps
    assert gov.max_fps(_Cfg({"vision.thermal.enabled": False}), 3.0, 0) == 3.0


def test_adaptive_rate():
    from guardian.vision.pipeline import AdaptiveRate
    cfg = _Cfg({"vision.adaptive.enabled": True, "vision.adaptive.idle_fps": 1.5, "vision.adaptive.hold_s": 10})
    r = AdaptiveRate()
    assert r.fps(cfg, 3.0, 100) == 1.5 and not r.active
    r.saw_candidate(cfg, 100)
    assert r.fps(cfg, 3.0, 109) == 3.0 and r.active
    assert r.fps(cfg, 3.0, 111) == 1.5
    assert r.fps(cfg, 1.0, 111) == 1.0                                  # max_fps dari web tetap batas atas
    assert r.fps(_Cfg({"vision.adaptive.enabled": False}), 3.0, 111) == 3.0


def test_weak_candidate_wakes_up_but_does_not_alarm():
    """Keyakinan antara wake_conf dan conf: fps naik, tetapi bukan deteksi (tidak tampil, tidak memicu alarm)."""
    import cv2
    from guardian.vision import pipeline as pl
    from guardian.state import State

    class _Det:
        def detect(self, img, conf, iou):
            assert conf == 0.25
            return [{"label": "pisau", "conf": 0.3, "box": [1, 2, 3, 4]}], {"infer": 1.0}

    cfg = _Cfg({"vision.adaptive.enabled": True, "vision.classes": ["pisau"], "vision.conf": 0.45})
    state, hits = State(), []
    p = pl.VisionPipeline(cfg, state, None, Preprocessor(), FrameProcessor(_Det()), lambda *a: hits.append(a))
    jpeg = cv2.imencode(".jpg", np.zeros((48, 64, 3), np.uint8))[1].tobytes()
    for _ in range(5):
        p._process(jpeg)
    assert p.rate.fps(cfg, 3.0, time.monotonic()) == 3.0
    assert hits == [] and state.value("vision", "detections") == [] and p._proc_jpeg is None


def test_letterbox_rectangular_and_detector_reads_model_size():
    out, r, pad = letterbox(np.zeros((240, 320, 3), np.uint8), (256, 320))
    assert out.shape == (256, 320, 3) and r == 1.0 and pad == (0, 8)


def test_active_model_exists_and_runs():
    """Model di config.yaml ada di repo, berukuran 320x256, dan cocok dengan names."""
    pytest.importorskip("onnxruntime")
    from guardian.config import BASE_DIR, load_config
    from guardian.vision.detector import Detector
    det = Detector(load_config().section("vision"), BASE_DIR)
    assert det.input_hw == (256, 320)
    dets, _ = det.detect(np.zeros((240, 320, 3), np.uint8), 0.45, 0.45)
    assert dets == [] and det.names == ["gunting", "pisau"] == det.backend.meta_names


def test_pipeline_skips_encode_without_viewer(monkeypatch):
    import cv2
    import time
    from guardian.vision import pipeline as pl
    from guardian.state import State

    img = np.zeros((48, 64, 3), np.uint8)
    jpeg = cv2.imencode(".jpg", img)[1].tobytes()
    p = pl.VisionPipeline(_Cfg({"vision.enabled": True}), State(), reader=None,
                          preprocessor=Preprocessor(PreprocessConfig()), processor=FrameProcessor(),
                          on_trigger=lambda *a: None)
    calls = []
    real = cv2.imencode
    monkeypatch.setattr(cv2, "imencode", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    p._last_view = 0.0
    p._process(jpeg)
    assert calls == [] and p._proc_jpeg is None and p._raw_jpeg == jpeg
    p.latest()  # ada penonton
    p._process(jpeg)
    assert calls and p._proc_jpeg


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
@pytest.mark.parametrize("flip", ["none", "h", "v"])
@pytest.mark.parametrize("roi", [None, (0.1, 0.2, 0.7, 0.6)])
def test_box_to_raw_inverts_geometry(rotate, flip, roi):
    """Kotak yang ditemukan di frame hasil preprocess harus kembali tepat ke posisinya di frame raw."""
    raw = np.zeros((240, 320, 3), np.uint8)
    raw[100:140, 150:210] = 255  # objek di raw: xyxy (150,100,210,140)
    cfg = PreprocessConfig.from_dict({"rotate": rotate, "flip": flip, "roi": list(roi) if roi else None})
    pre = Preprocessor(cfg)
    proc = pre.apply(raw)
    ys, xs = np.nonzero(proc[:, :, 0])
    box = [xs.min(), ys.min(), xs.max() + 1, ys.max() + 1]
    got = Preprocessor.box_to_raw(box, 320, 240, cfg)
    assert got == pytest.approx([150, 100, 210, 140], abs=1)


def test_pipeline_sends_dets_in_raw_coords_and_clears_once():
    import cv2
    from guardian.vision import pipeline as pl
    from guardian.state import State

    class _Det:
        def __init__(self):
            self.dets = [{"label": "senjata_tajam", "conf": 0.9, "box": [10, 20, 30, 40]}]

        def detect(self, img, conf, iou):
            return list(self.dets), {"infer": 1.0}

    det = _Det()
    sent = []
    jpeg = cv2.imencode(".jpg", np.zeros((48, 64, 3), np.uint8))[1].tobytes()
    cfg = PreprocessConfig.from_dict({"flip": "h"})
    p = pl.VisionPipeline(_Cfg({"vision.enabled": True, "vision.classes": ["senjata_tajam"]}), State(),
                          reader=None, preprocessor=Preprocessor(cfg), processor=FrameProcessor(det),
                          on_trigger=lambda *a: None, on_dets=sent.append)
    p._process(jpeg)
    assert sent[-1]["w"] == 64 and sent[-1]["h"] == 48
    assert sent[-1]["dets"][0]["box"] == [34, 20, 54, 40]  # flip h: x -> 64 - x
    assert sent[-1]["dets"][0]["hot"] is True
    det.dets = []
    p._process(jpeg)
    p._process(jpeg)
    assert len(sent) == 2 and sent[-1]["dets"] == []  # kosong dikirim sekali saja


def test_names_from_onnx_metadata_when_config_mismatch():
    from guardian.vision.detector import Detector, _names_from_meta

    assert _names_from_meta("{0: 'pisau', 1: 'gunting'}") == ["pisau", "gunting"]
    assert _names_from_meta("bukan python") == []
    assert _names_from_meta(None) == []

    class FakeBackend:
        meta_names = ["pisau", "gunting"]

    det = Detector.__new__(Detector)
    det.backend = FakeBackend()
    det._names_cfg = ["pisau", "celurit", "parang_golok", "gunting", "tongkat_pemukul"]  # config model lama
    det.names = det._names_cfg
    det._resolve_names(2)
    assert det.names == ["pisau", "gunting"]

    det._names_cfg = det.names = ["a", "b"]  # config cocok jumlahnya -> config menang
    det._resolve_names(2)
    assert det.names == ["a", "b"]


@pytest.mark.parametrize("cause", ["stream_putus", "dijeda"])
def test_last_detection_cleared_without_new_frames(monkeypatch, cause):
    """Stream putus / pipeline dijeda: deteksi terakhir tidak boleh terus dianggap ada."""
    import time
    import cv2
    from guardian.vision import pipeline as pl
    from guardian.state import State

    monkeypatch.setattr(pl, "DETS_STALE_S", 0.05)
    jpeg = cv2.imencode(".jpg", np.zeros((48, 64, 3), np.uint8))[1].tobytes()

    class _Det:
        def detect(self, img, conf, iou):
            return [{"label": "pisau", "conf": 0.9, "box": [1, 2, 3, 4]}], {"infer": 1.0}

    class _Reader:
        seq = 1

        def wait_new(self, last_seq, timeout):
            time.sleep(0.01)
            return jpeg, 0.0, self.seq

        def latest(self):
            return jpeg, 0.0, self.seq

    state, sent, reader = State(), [], _Reader()
    p = pl.VisionPipeline(_Cfg({"vision.max_fps": 1000, "vision.thermal.enabled": False}), state, reader=reader,
                          preprocessor=Preprocessor(PreprocessConfig()), processor=FrameProcessor(_Det()),
                          on_trigger=lambda *a: None, on_dets=sent.append)

    def wait(cond):
        end = time.monotonic() + 3
        while not cond() and time.monotonic() < end:
            time.sleep(0.005)
        return cond()

    if cause == "dijeda":
        monkeypatch.setattr(pl, "DETS_STALE_S", 60)
    p.start()
    try:
        assert wait(lambda: sent and sent[0]["dets"])
        if cause == "dijeda":
            p.pause(True)
            reader.seq = 2
        assert wait(lambda: sent[-1]["dets"] == [])
        assert state.value("vision", "detections") == []
        assert not any(p._temporal._hits)
    finally:
        p.stop()
        p.join(2)
