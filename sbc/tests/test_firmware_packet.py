"""Uji silang paket kamera: C++ firmware (kamera esp32s3/include/packet.h) lawan usb_protocol.py."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from guardian.ingest import usb_protocol as P

INC = Path(__file__).resolve().parents[2] / "kamera esp32s3" / "include"
SRC = r"""
#include <cstdio>
#include <iterator>
#include <iostream>
#include <vector>
#include "packet.h"
int main(int argc, char **argv) {
  std::vector<uint8_t> in(std::istreambuf_iterator<char>(std::cin), {});
  if (argv[1][0] == 'e') {
    uint8_t h[16];
    packet::writeHeader(h, 0x01, 0xBEEF, in.data(), in.size());
    fwrite(h, 1, 16, stdout);
    fwrite(in.data(), 1, in.size(), stdout);
  } else if (argv[1][0] == 'a') {
    packet::Audio a;
    a.first = 0x01020304;
    for (size_t i = 0; i < packet::AUDIO_SAMPLES; i++) a.pcm[i] = (int16_t)(i * 50 - 9000);
    uint8_t h[16];
    packet::writeHeader(h, packet::T_AUDIO, 1, (const uint8_t *)&a, sizeof(a));
    fwrite(h, 1, 16, stdout);
    fwrite(&a, 1, sizeof(a), stdout);
  } else {
    static packet::Parser<1024> p;
    for (uint8_t b : in)
      for (bool r = p.push(b); r; r = p.next()) printf("%d %.*s\n", p.type(), (int)p.size(), (const char *)p.data());
  }
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    if not shutil.which("g++"):
        pytest.skip("g++ tidak ada")
    d = tmp_path_factory.mktemp("fw")
    (d / "t.cpp").write_text(SRC)
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", "-fsanitize=address,undefined", "-I", str(INC),
                    str(d / "t.cpp"), "-o", str(d / "t")], check=True)
    return d / "t"


def run(exe, mode, data):
    return subprocess.run([exe, mode], input=data, capture_output=True, check=True).stdout


def test_firmware_frame_is_read_by_python(exe):
    for payload in (b"", b"abc", os.urandom(50000)):
        out = run(exe, "e", payload)
        assert out == P.encode(P.T_FRAME, payload, 0xBEEF)
        assert P.Decoder().feed(out) == [(P.T_FRAME, payload)]


def test_python_commands_are_read_by_firmware(exe):
    a, b = P.encode(P.T_CMD, b'{"hello":true}'), P.encode(P.T_CAMERA_SET, b'{"quality":10}')
    bad = bytearray(a)
    bad[20] ^= 1
    want = '17 {"hello":true}\n16 {"quality":10}\n'.encode()
    # a[:18] = paket terpotong: paket berikutnya tertelan dulu, tetapi tetap keluar
    for junk in (b"", b"GDGDV", bytes(bad), P.encode(P.T_CMD, b"x" * 1025), a[:18]):
        assert run(exe, "d", junk + a + b) == want, junk


def test_firmware_audio_is_read_by_python(exe):
    (typ, payload), = P.Decoder().feed(run(exe, "a", b""))
    first, pcm = P.decode_audio(payload)
    assert (typ, first, len(pcm)) == (P.T_AUDIO, 0x01020304, 1024)
    assert int.from_bytes(pcm[2:4], "little", signed=True) == 50 - 9000
    import re
    from guardian.audio.mic import RATE
    assert int(re.search(r"#define MIC_RATE (\d+)", (INC / "config.h").read_text())[1]) == RATE


def test_sensor_ranges_match():
    """Batas parameter di firmware (SPECS) sama dengan yang diperiksa vest."""
    import re

    from guardian.vision import camera_presets as C
    cpp = (INC.parent / "src" / "camera_tuning.cpp").read_text(encoding="utf-8")
    specs = re.findall(r'\{"(\w+)", (K_\w+), (-?\d+), (-?\d+), (-?\d+)\}', cpp)
    assert {k: (int(lo), int(hi)) for k, kind, lo, hi, _ in specs if kind == "K_INT"} == C.INT_RANGES
    assert {k for k, kind, *_ in specs if kind == "K_BOOL"} == set(C.BOOL_KEYS)
    assert re.findall(r'"(\w+)"', re.search(r"FRAMESIZE_NAMES\[\] = \{(.*?)\}", cpp)[1]) == C.FRAMESIZES
