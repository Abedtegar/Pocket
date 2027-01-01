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
