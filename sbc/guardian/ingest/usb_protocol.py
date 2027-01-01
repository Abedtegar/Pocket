"""Paket kamera lewat USB serial (docs/SMART_VEST.md bagian 3).

HARUS cocok dengan `kamera esp32s3/src/usb_link.cpp`. Angka little-endian:
penanda "GDV1" | jenis u8 | 0 | urut u16 | panjang u32 | CRC32(byte 4-11 + isi) u32 | isi
"""
from __future__ import annotations

import struct
import zlib

MAGIC = b"GDV1"
HEADER = struct.Struct("<4sBBHII")
MAX_PAYLOAD = 262144

T_FRAME, T_STATUS, T_CAMERA_STATE, T_LOG, T_AUDIO = 0x01, 0x02, 0x03, 0x04, 0x05   # XIAO -> Pi
T_CAMERA_SET, T_CMD = 0x10, 0x11                                    # Pi -> XIAO
TYPES = {T_FRAME, T_STATUS, T_CAMERA_STATE, T_LOG, T_AUDIO, T_CAMERA_SET, T_CMD}


def encode_audio(first_sample: int, pcm: bytes) -> bytes:
    """Isi paket T_AUDIO: nomor sampel pertama u32 + PCM16 mono 16 kHz."""
    return struct.pack("<I", first_sample & 0xFFFFFFFF) + pcm


def decode_audio(payload: bytes) -> tuple[int, bytes]:
    return struct.unpack_from("<I", payload)[0], payload[4:]


def encode(type_: int, payload: bytes, seq: int = 0) -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"isi paket {len(payload)} byte melebihi batas {MAX_PAYLOAD}")
    head = struct.pack("<BBHI", type_, 0, seq & 0xFFFF, len(payload))
    return MAGIC + head + struct.pack("<I", zlib.crc32(payload, zlib.crc32(head))) + payload


class Decoder:
    """Potongan byte -> paket utuh. Paket rusak dibuang, lalu penanda berikutnya dicari."""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.bad = 0       # paket rusak / terpotong
        self.lost = 0      # paket hilang menurut nomor urut
        self._seq: int | None = None

    def feed(self, data: bytes) -> list[tuple[int, bytes]]:
        self.buf += data
        out: list[tuple[int, bytes]] = []
        while True:
            i = self.buf.find(MAGIC)
            if i < 0:
                del self.buf[:-(len(MAGIC) - 1)]  # sisakan awal penanda yang mungkin terpotong
                return out
            if i:
                del self.buf[:i]
            if len(self.buf) < HEADER.size:
                return out
            _, typ, rsv, seq, size, crc = HEADER.unpack_from(self.buf)
            if typ not in TYPES or rsv != 0 or size > MAX_PAYLOAD:
                self._skip()
                continue
            end = HEADER.size + size
            if len(self.buf) < end:
                return out
            if zlib.crc32(self.buf[HEADER.size:end], zlib.crc32(self.buf[4:12])) != crc:
                self._skip()  # hanya lewati penanda: paket utuh bisa ada di dalam isi yang terpotong
                continue
            payload = bytes(self.buf[HEADER.size:end])
            del self.buf[:end]
            if self._seq is not None:
                self.lost += (seq - self._seq - 1) & 0xFFFF
            self._seq = seq
            out.append((typ, payload))

    def _skip(self) -> None:
        self.bad += 1
        del self.buf[:len(MAGIC)]
