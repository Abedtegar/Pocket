"""Deteksi suara: saringan kekerasan, suara berulang, kata "tolong", dan penggabungan dengan tanda bahaya lain."""
import os
import time

import numpy as np
import pytest

from guardian.audio.detector import CHUNK, SoundDetector
from guardian.audio.mel import PATCH, log_mel
from guardian.audio.monitor import AlarmFusion, SoundMonitor
from guardian.audio.worker import SoundWorker
from guardian.config import BASE_DIR, Config, load_config
from guardian.state import State

CFG = Config({"heart_rate": {"high_bpm": 120}, "mic": {"distress_window_s": 30}})


def noise(level_db, seed=0):
    x = np.random.default_rng(seed).standard_normal(CHUNK) * 10 ** (level_db / 20)
    return (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()


class Fake:
    """Model palsu: skor teriakan / kata diatur test."""
    def __init__(self):
        self.calls, self.scream, self.tolong = 0, 0.0, [0.0, 0.0]

    def s(self, mel):
        self.calls += 1
        assert mel.shape == (2, 96, 64)
        out = np.zeros((2, 521))
        out[:, 11] = self.scream
        out[:, 0] = 0.9                                     # ucapan bukan teriakan
        return out

    def w(self, mel):
        return np.array([[1 - p, 0, p] for p in self.tolong])


def quiet(d, n=20):
    for i in range(n):
        assert not d.process(noise(-60, i), False, "normal")["loud"]


def test_model_runs_only_when_much_louder_than_surroundings():
    f = Fake()
    d = SoundDetector({}, f.s)
    quiet(d)
    assert f.calls == 0
    assert d.process(noise(-20), False, "normal")["loud"] and f.calls == 1
    f2 = Fake()
    crowd = SoundDetector({}, f2.s)
    for i in range(20):
        crowd.process(noise(-20, i), False, "normal")       # tempat ramai: tingkat yang sama bukan lonjakan
    assert f2.calls <= 1
    low = SoundDetector({}, f2.s)
    quiet(low)
    assert not low.process(noise(-45), False, "normal")["loud"]    # melonjak, tetapi tetap pelan


def test_scream_needs_two_of_three_and_is_ignored_while_speaker_sounds():
    f = Fake()
    d = SoundDetector({}, f.s)
    quiet(d)
    f.scream = 0.8
    first = d.process(noise(-15), False, "normal")
    assert (first["label"], first.get("scream")) == ("teriakan", None)
    assert d.process(noise(-15), False, "normal")["scream"]
    assert not d.process(noise(-15), False, "normal").get("scream")      # hitungan mulai lagi
    for _ in range(4):
        assert d.process(noise(-15), True, "normal") == {"loud": False}
    f.scream = 0.15                                         # cukup untuk "normal", kurang untuk "ramai"
    for sens, want in (("ramai", False), ("normal", True)):
        d.reset()
        quiet(d)
        assert any(d.process(noise(-15), False, sens).get("scream") for _ in range(3)) is want


def test_word_counted_once_per_utterance():
    f = Fake()
    d = SoundDetector({"help_count": 2, "help_window_s": 5}, f.s, f.w)
    quiet(d)

    def say(pattern):
        f.tolong = pattern
        return d.process(noise(-15), False, "normal")["help"]
    assert not say([0.95, 0.95]) and not say([0.95, 0.95])  # satu kata panjang
    assert not say([0, 0])
    assert say([0, 0.95])                                   # kata kedua dalam 5 s
    assert not say([0.95, 0])                               # hitungan mulai lagi
    for _ in range(11):
        say([0, 0])
    assert not say([0.95, 0])                               # kata lama sudah lewat 5 s
    d.cfg["help_count"] = 3
    assert not say([0, 0]) and not say([0.95, 0])


def test_two_words_without_pause_count_as_two():
    d = SoundDetector({"help_count": 2, "help_window_s": 5}, (f := Fake()).s, f.w)
    quiet(d)
    f.tolong = [0.95, 0.95]                                 # skor tidak sempat turun di antara dua kata
    assert [d.process(noise(-15), False, "normal")["help"] for _ in range(3)] == [False, False, True]


def test_sound_on_chunk_edge_is_loud():
    d = SoundDetector({}, (f := Fake()).s, f.w)
    quiet(d)
    loud, soft = np.frombuffer(noise(-15), np.int16), np.frombuffer(noise(-60), np.int16)
    half = 1920                                             # 120 ms di tiap sisi batas: 240 ms seluruhnya
    d.process(np.concatenate([soft[:-half], loud[:half]]).tobytes(), False, "normal")
    assert d.process(np.concatenate([loud[:half], soft[:-half]]).tobytes(), False, "normal")["loud"]


def test_fusion():
    now = 1000.0
    scream = {"scream": True, "label": "teriakan", "score": 0.7}
    f = AlarmFusion(CFG)
    assert [t for t, _ in f.update(scream, now, 90, 0, 0)] == ["scream"]
    assert f.update({}, now + 5, 110, 0, 0) == []
    late = f.update({}, now + 20, 131, 0, 0)                # detak baru naik belakangan
    assert late == [("distress", {"label": "teriakan", "score": 0.7, "with": "hr"})]
    assert f.update({}, now + 21, 131, 0, 0) == []          # sekali saja
    assert [t for t, _ in f.update(scream, now, 150, now - 29, 0)] == ["distress"]
    assert f.update({}, now + 1, None, 0, 0) == []
    f = AlarmFusion(CFG)
    assert [t for t, _ in f.update(scream, now, None, now - 31, 0)] == ["scream"]
    assert f.update({}, now + 31, 200, 0, 0) == []          # kedaluwarsa
    f = AlarmFusion(CFG)                                    # senjata / detak sudah beralarm: jangan alarm kedua
    assert [t for t, _ in f.update(scream, now, 150, now, now - 3)] == ["scream"]
    assert f.update({"help": True, "word": 0.9, "scream": True}, now, 150, now, 0) == [("help_call", {"score": 0.9})]
    assert f.update({}, now + 1, 150, now, 0) == []


def test_monitor_chunks_mic_audio_and_follows_sensitivity():
    class Mic:
        enabled = True

        def add_listener(self, cb):
            self.cb = cb

    class Worker:
        calls = []

        def process(self, pcm, muted, sens):
            self.calls.append((len(pcm), muted, sens))
            return {"loud": True, "scream": True, "label": "tangisan", "score": 0.5, "level_db": -10.0, "noise_db": -50.0}

        def close(self):
            pass
    cfg = Config({"mic": {"sensitivity": "normal"}, "heart_rate": {"high_bpm": 120}})
    mic, st, out = Mic(), State(), []
    st.update("hr", bpm=140, finger=True, ts=time.time())
    m = SoundMonitor(cfg, st, mic, lambda t, d: out.append((t, d)), worker=Worker())
    m.start()
    time.sleep(0.05)
    for i in range(16):
        mic.cb(bytes(1024), i == 3)
    time.sleep(0.2)
    assert Worker.calls == [(16000, True, "normal")]
    assert out == [("distress", {"label": "tangisan", "score": 0.5, "with": "hr"})]
    assert st.value("mic", "noise_db") == -50.0
    cfg.set("mic.sensitivity", "mati")
    for _ in range(40):
        mic.cb(bytes(1024), False)
    time.sleep(0.1)
    assert len(Worker.calls) == 1
    m.stop()


def test_real_model_in_its_own_process():
    """Model asli dimuat di proses suara; derau bukan teriakan, dan model hilang tidak mematikan vest."""
    pytest.importorskip("onnxruntime")
    ready = []
    w = SoundWorker(load_config().section("mic"), BASE_DIR, ready.append)
    try:
        for i in range(6):
            res = w.process(noise(-60, i), False, "normal")
        for i in range(4):
            res = w.process(noise(-15, i), False, "normal")
        assert ready == [None] and w.proc.pid != os.getpid()
        assert res["score"] < 0.1 and "scream" not in res and res["ms"] > 0
    finally:
        w.close()
    w = SoundWorker({"model": "tidak_ada.onnx"}, BASE_DIR, ready.append)
    try:
        assert w.process(noise(-15), False, "normal") == {"loud": False} and "tidak ditemukan" in ready[-1]
    finally:
        w.close()


def test_log_mel_shape_and_band():
    t = np.arange(PATCH) / 16000
    m = log_mel(np.sin(2 * np.pi * 1000 * t).astype(np.float32))
    assert m.shape == (96, 64)
    assert int(m.mean(0).argmax()) in (19, 20)            # 1 kHz di skala mel YAMNet
