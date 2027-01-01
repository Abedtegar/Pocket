import subprocess
import threading
import time
from pathlib import Path

from guardian.outputs import speaker as spk
from guardian.outputs.speaker import Speaker, card_of, parse_volume, pick_control

SCONTENTS = """Simple mixer control 'Speaker',0
  Capabilities: pvolume pswitch pswitch-joined
  Playback channels: Front Left - Front Right
Simple mixer control 'Mic',0
  Capabilities: pvolume pvolume-joined cvolume cvolume-joined pswitch cswitch
Simple mixer control 'Auto Gain Control',0
  Capabilities: pswitch pswitch-joined
"""


def test_card_of():
    assert card_of("plughw:CARD=Device,DEV=0") == "Device"
    assert card_of("hw:3,0") == "3"
    assert card_of("plughw:1") == "1"
    assert card_of("default") is None


def test_pick_control_and_volume():
    assert pick_control(SCONTENTS) == "Speaker"
    assert pick_control(SCONTENTS, preferred=("PCM",)) == "Speaker"  # fallback: playback pertama
    assert pick_control("Simple mixer control 'AGC',0\n  Capabilities: pswitch\n") is None
    assert parse_volume("  Front Left: Playback 151 [100%] [0.00dB] [on]") == 100


def test_device_present(tmp_path, monkeypatch):
    cards = tmp_path / "cards"
    cards.write_text(" 0 [audiocodec     ]: audiocodec - audiocodec\n 3 [Device         ]: USB-Audio - USB PnP\n")
    monkeypatch.setattr(spk, "CARDS_FILE", cards)
    assert Speaker("plughw:CARD=Device,DEV=0", tmp_path).device_present()
    assert Speaker("hw:3,0", tmp_path).device_present()
    assert not Speaker("plughw:CARD=Other,DEV=0", tmp_path).device_present()


class FakeProc:
    def __init__(self, rc, err=b""):
        self.returncode, self._err = rc, err

    def communicate(self, timeout=None):
        return b"", self._err

    def poll(self):
        return self.returncode


def _setup(tmp_path, monkeypatch, aplay_rc=0, aplay_err=b""):
    (tmp_path / "test.wav").write_bytes(b"RIFF")
    monkeypatch.setattr(spk, "CARDS_FILE", tmp_path / "missing")  # tidak bisa dibaca -> dianggap ada
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        out = SCONTENTS if "scontents" in cmd else "  Front Left: Playback 120 [80%] [-3.00dB] [on]\n"
        return subprocess.CompletedProcess(cmd, 0, out, "")

    monkeypatch.setattr(spk.subprocess, "run", fake_run)
    monkeypatch.setattr(spk.subprocess, "Popen", lambda cmd, **kw: (calls.append(cmd), FakeProc(aplay_rc, aplay_err))[1])
    return calls


def test_self_test_sets_volume_and_plays(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch)
    sp = Speaker("plughw:CARD=Device,DEV=0", tmp_path, volume_pct=80)
    sp.start()
    res = sp.self_test()
    sp.stop()
    assert res["ok"] and res["volume"]["control"] == "Speaker" and res["volume"]["volume_pct"] == 80
    assert ["amixer", "-M", "-c", "Device", "sset", "Speaker", "80%", "unmute"] in calls
    assert calls[-1][:4] == ["aplay", "-q", "-D", "plughw:CARD=Device,DEV=0"]


def test_first_sound_waits_for_the_software_volume(tmp_path, monkeypatch):
    """Kontrol softvol baru ada setelah device dibuka: device dibuka dengan hening dulu, juga bila nama kontrolnya sudah ditulis di config."""
    calls = _setup(tmp_path, monkeypatch)
    real = spk.subprocess.run
    monkeypatch.setattr(spk.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "Unable to find simple control")
                        if cmd[0] == "amixer" and not any(c[0] == "aplay" for c in calls) else real(cmd, **kw))
    sp = Speaker("guardian", tmp_path, volume_pct=80, mixer_control="Guardian", card="Device")
    sp.start()
    assert sp.self_test()["volume"]["ok"]
    sp.stop()
    assert calls[0][0] == "aplay" and "raw" in calls[0]


def test_self_test_reports_aplay_error(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, aplay_rc=1, aplay_err=b"aplay: main:831: audio open error: Device or resource busy")
    sp = Speaker("plughw:CARD=Device,DEV=0", tmp_path, volume_pct=None)
    sp.start()
    res = sp.self_test()
    sp.stop()
    assert not res["ok"] and "busy" in res["error"]
    assert res["volume"]["control"] is None  # volume_pct None -> amixer tidak disentuh


def test_self_test_missing_card(tmp_path, monkeypatch):
    cards = tmp_path / "cards"
    cards.write_text(" 0 [audiocodec     ]: audiocodec - audiocodec\n")
    monkeypatch.setattr(spk, "CARDS_FILE", cards)
    res = Speaker("plughw:CARD=Device,DEV=0", tmp_path).self_test()
    assert not res["ok"] and res["present"] is False


def test_with_preroll_prepends_silence(tmp_path):
    import wave
    p = tmp_path / "a.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(1000)
        w.writeframes(b"\x01\x00" * 10)
    from io import BytesIO
    data = spk.with_preroll(str(p), 200)
    with wave.open(BytesIO(data), "rb") as r:
        assert r.getnframes() == 200 + 10
        frames = r.readframes(210)
    assert frames[:400] == b"\0" * 400 and frames[400:] == b"\x01\x00" * 10
    assert spk.with_preroll(str(p), 0) is None
    (tmp_path / "bad.wav").write_bytes(b"RIFF")
    assert spk.with_preroll(str(tmp_path / "bad.wav"), 200) is None  # bukan WAV valid -> putar apa adanya
