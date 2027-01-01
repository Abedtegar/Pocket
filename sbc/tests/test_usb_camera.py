"""Kamera USB: protokol paket dan pembaca, diuji lewat port serial palsu (tools/fake_vest.py)."""
import struct
import json
import sys
import time
from pathlib import Path

import pytest

from guardian.ingest import usb_protocol as P
from guardian.ingest.usb_camera import UsbCamera
from guardian.state import State

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))


def test_packet_layout_is_the_documented_contract():
    """Contoh byte tetap; firmware memakai susunan yang sama (docs/SMART_VEST.md bagian 3)."""
    assert P.encode(P.T_CMD, b"{}", seq=0x0102).hex() == "474456311100020102000000" + "de820360" + "7b7d"


def test_decoder_byte_by_byte_and_lost_count():
    d = P.Decoder()
    stream = P.encode(P.T_FRAME, b"satu", 65535) + P.encode(P.T_LOG, b"", 0) + P.encode(P.T_FRAME, b"dua", 3)
    got = [p for b in stream for p in d.feed(bytes([b]))]
    assert got == [(P.T_FRAME, b"satu"), (P.T_LOG, b""), (P.T_FRAME, b"dua")]
    assert d.lost == 2 and d.bad == 0


def test_decoder_recovers_from_damage():
    good = P.encode(P.T_STATUS, b'{"uptime":1}')
    flipped = bytearray(P.encode(P.T_FRAME, b"a" * 50))
    flipped[30] ^= 1
    absurd = P.MAGIC + struct.pack("<BBHII", P.T_FRAME, 0, 0, 2**31, 0)
    for junk in (b"boot log\r\n", b"GDV", bytes(flipped), absurd):
        assert P.Decoder().feed(junk + good) == [(P.T_STATUS, b'{"uptime":1}')], junk
    # paket terpotong: paket berikutnya tertelan di dalam isinya, tetapi tetap harus ditemukan
    d = P.Decoder()
    got = d.feed(P.encode(P.T_FRAME, b"b" * 200)[:100] + good) + d.feed(good * 5)
    assert got == [(P.T_STATUS, b'{"uptime":1}')] * 6


class Bus:
    def __init__(self):
        self.msgs = []

    def publish_threadsafe(self, topic, msg=None):
        self.msgs.append(topic)


def wait(cond, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def rig(tmp_path):
    from fake_vest import FakeCamera
    cam = FakeCamera(str(tmp_path / "cam"), fps=20)
    bus, state = Bus(), State()
    r = UsbCamera(str(tmp_path / "cam"), state, bus)
    r.start()
    cam.start()
    yield cam, r, bus, state
    r.stop()
    cam.stop()
    r.join(3)
    cam.join(3)


def test_frames_params_reboot_and_garbage(rig):
    cam, r, bus, state = rig
    assert wait(lambda: "camera_online" in bus.msgs and r.latest()[2] > 2)
    assert r.latest()[0][:2] == b"\xff\xd8"
    assert wait(lambda: state.value("camera", "esp_state"))
    assert state.value("camera", "cam_ok") is True and state.value("stream", "connected") is True

    assert r.set_camera({"framesize": "VGA", "brightness": 1})
    assert wait(lambda: state.value("camera", "esp_state")["framesize"] == "VGA")
    assert (P.T_CAMERA_SET, {"framesize": "VGA", "brightness": 1}) in cam.received

    assert r.set_camera({"fps": 4})                            # laju stream benar-benar berubah
    assert wait(lambda: state.value("camera", "esp_state")["fps"] == 4)
    seq = r.latest()[2]
    time.sleep(1.5)
    assert 4 <= r.latest()[2] - seq <= 8
    assert r.set_camera({"fps": 20})

    cam.garbage = True
    assert wait(lambda: state.get("raw")["camera_link"]["bad"] > 0)
    seq = r.latest()[2]
    assert wait(lambda: r.latest()[2] > seq + 3)

    time.sleep(2.2)  # uptime simulator harus > 0 supaya reboot terlihat
    assert bus.msgs.count("camera_online") == 1
    cam.reboot()
    assert wait(lambda: bus.msgs.count("camera_online") == 2)  # preset dikirim ulang setelah XIAO reboot


def test_offline_camera_has_no_fresh_photo(rig):
    cam, r, _, _ = rig
    assert wait(lambda: r.latest()[2] > 0)
    cam.on = False
    time.sleep(0.5)
    assert r.latest_fresh(10) and r.latest_fresh(0.2) is None


def test_sensor_that_comes_back_gets_its_settings_again():
    bus = Bus()
    r = UsbCamera("/tidak/ada", State(), bus)
    for up, ok in enumerate((True, True, False, False, True, True)):
        r.handle(P.T_STATUS, json.dumps({"uptime": up, "cam_ok": ok}).encode())
    assert bus.msgs == ["camera_online"] * 2


def test_missing_port_rejects_commands(tmp_path):
    r = UsbCamera(str(tmp_path / "tidak_ada"), State(), Bus())
    r.start()
    time.sleep(0.2)
    assert not r.set_camera({"brightness": 1})
    r.stop()
