"""Simulator smart vest: kamera + mikrofon USB (port serial palsu) + band detak jantung, tanpa hardware.

    python tools/fake_vest.py --video uji.mp4 --audio teriak.wav

Lalu di config.yaml: camera.port: /tmp/fake_cam  dan  band.address: "tcp:127.0.0.1:8092"

Ketik lalu Enter:
    n = detak normal   h = tinggi (135)   l = rendah (40)   f = lepas/pasang sensor
    m = putar file --audio sekali (di luar itu mikrofon berisi derau pelan)
    b = band mati/hidup   c = kamera mati/hidup   r = kamera reboot   x = kirim byte rusak   q = keluar
"""
from __future__ import annotations

import argparse
import json
import os
import random
import select
import socket
import struct
import subprocess
import sys
import threading
import time
import tty
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from guardian.ingest import usb_protocol as P  # noqa: E402
from guardian.sensors.band import BATT_UUID, DIAG_UUID, HR_UUID  # noqa: E402

FRAMESIZES = {"QQVGA": (160, 120), "QVGA": (320, 240), "CIF": (400, 296), "VGA": (640, 480), "SVGA": (800, 600)}


class FakeCamera(threading.Thread):
    """Meniru firmware kamera di ujung pty; `link` = symlink yang dibuka guardian."""

    def __init__(self, link: str, fps: float = 10, video: str | None = None, audio: str | None = None):
        super().__init__(daemon=True)
        self.link = link
        self.mic = False                    # XIAO diam sampai menerima {"mic": true}
        self.clip = self._load(audio) if audio else np.zeros(0, np.int16)
        self.play_at: int | None = None     # posisi pemutaran clip
        self.mic_pos = 0
        self.mic_t0 = 0.0
        self.cap = cv2.VideoCapture(video) if video else None
        self.clock = time.time
        self.video_t0: float | None = None
        self.video_pos = 0                  # gambar video yang sudah lewat
        self.video_img = None
        self.params = {"framesize": "QVGA", "fps": fps, "quality": 12, "brightness": 0, "contrast": 0, "hmirror": 0, "vflip": 0}
        self.received: list[tuple[int, dict]] = []
        self.on = True
        self.garbage = False
        self.start_t = time.time()
        self.seq = self.dropped = 0
        self._stop = threading.Event()
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)
        os.set_blocking(self.master, False)
        if os.path.islink(link):
            os.unlink(link)
        os.symlink(os.ttyname(self.slave), link)

    @staticmethod
    def _load(path: str) -> np.ndarray:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "s16le", "-ar", "16000", "-ac", "1", "-"],
                             capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.int16)

    def play_audio(self) -> None:
        self.play_at = 0

    def _audio(self, now: float) -> None:
        """Kirim sampel yang sudah "terekam" sampai sekarang, 512 per paket seperti firmware."""
        if not self.mic:
            return
        while (self.mic_pos + 512) / 16000 <= now - self.mic_t0:
            pcm = np.random.default_rng(self.mic_pos).normal(0, 30, 512).astype(np.int16)
            if self.play_at is not None:
                part = self.clip[self.play_at:self.play_at + 512]
                pcm[:len(part)] = part
                self.play_at = self.play_at + 512 if len(part) == 512 else None
            self._write(P.T_AUDIO, P.encode_audio(self.mic_pos, pcm.tobytes()))
            self.mic_pos += 512

    def reboot(self) -> None:
        self.start_t, self.mic = time.time(), False

    def stop(self) -> None:
        self._stop.set()

    def _write(self, type_: int, payload: bytes) -> None:
        pkt = P.encode(type_, payload, self.seq)
        self.seq += 1
        sent, t0 = 0, time.time()
        while sent < len(pkt):
            try:
                sent += os.write(self.master, pkt[sent:sent + 4096])
            except BlockingIOError:
                if time.time() - t0 > 0.5:  # tidak ada yang membaca: buang, seperti firmware
                    self.dropped += 1
                    return
                time.sleep(0.002)

    def _video(self):
        """Gambar video untuk saat ini: dilewati atau diulang mengikuti fps videonya, jadi gerakannya tidak melambat."""
        fps = self.cap.get(cv2.CAP_PROP_FPS) or 25
        now = self.clock()
        if self.video_t0 is None:
            self.video_t0 = now
        while self.video_pos <= (now - self.video_t0) * fps:
            if not self.cap.grab():
                if self.video_pos == 0:     # tidak terbaca sama sekali
                    return None
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                self.video_t0, self.video_pos = now, 0
                continue
            self.video_pos += 1
            self.video_img = None
        if self.video_img is None:
            ok, self.video_img = self.cap.retrieve()
        return self.video_img

    def _image(self) -> bytes:
        w, h = FRAMESIZES.get(self.params["framesize"], (320, 240))
        img = None
        if self.cap is not None:
            img = self._video()
            img = cv2.resize(img, (w, h)) if img is not None else None
        if img is None:
            img = np.full((h, w, 3), 60, np.uint8)
            x = int((np.sin(time.time()) * 0.4 + 0.5) * w)
            cv2.circle(img, (x, h // 2), max(8, h // 8), (0, 180, 255), -1)
            cv2.putText(img, time.strftime("%H:%M:%S"), (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
        img = cv2.convertScaleAbs(img, alpha=1 + 0.25 * self.params["contrast"], beta=25 * self.params["brightness"])
        if self.params["hmirror"]:
            img = cv2.flip(img, 1)
        if self.params["vflip"]:
            img = cv2.flip(img, 0)
        return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()

    def _status(self) -> None:
        self._write(P.T_STATUS, json.dumps({"uptime": int(time.time() - self.start_t), "heap": 120000, "cam_ok": True,
                                            "fps": self.params["fps"], "dropped": self.dropped, "mic_ok": True, "mic_dropped": 0,
                                            "fw": "simulator"}).encode())

    def _state(self) -> None:
        self._write(P.T_CAMERA_STATE, json.dumps({**self.params, "sensor": "SIM", "errors": {}}).encode())

    def run(self) -> None:
        dec = P.Decoder()
        next_frame = next_status = 0.0
        while not self._stop.is_set():
            if select.select([self.master], [], [], 0.01)[0]:
                try:
                    data = os.read(self.master, 4096)
                except OSError:
                    data = b""
                for typ, payload in dec.feed(data):
                    msg = json.loads(payload)
                    self.received.append((typ, msg))
                    if not self.on:
                        continue
                    if typ == P.T_CAMERA_SET:
                        self.params.update(msg)
                        self._state()
                    elif msg.get("hello"):
                        self._status()
                        self._state()
                    if isinstance(msg.get("mic"), bool) and msg["mic"] != self.mic:
                        self.mic, self.mic_pos, self.mic_t0 = msg["mic"], 0, time.time()
            now = time.time()
            if not self.on:
                continue
            if self.garbage:
                self.garbage = False
                os.write(self.master, P.encode(P.T_FRAME, b"x" * 500)[:200] + os.urandom(100))
            self._audio(now)
            if now >= next_status:
                next_status = now + 2
                self._status()
            if now >= next_frame:
                next_frame = now + 1 / self.params["fps"]
                self._write(P.T_FRAME, self._image())
        if os.path.islink(self.link):
            os.unlink(self.link)


class FakeBand(threading.Thread):
    """Mengirim notifikasi BLE mentah lewat TCP (dibaca SimClient)."""

    def __init__(self, port: int = 8092, interval: float = 1.0):
        super().__init__(daemon=True)
        self.mode, self.finger, self.on, self.interval = "normal", True, True, interval
        self.bpm = 78.0
        self.srv = socket.create_server(("127.0.0.1", port))
        self.port = self.srv.getsockname()[1]
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()
        self.srv.close()

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            with conn:
                try:
                    while self.on and not self._stop.is_set():
                        target = {"normal": 78, "high": 135, "low": 40}[self.mode]
                        self.bpm += (target - self.bpm) * 0.5 + random.uniform(-1, 1)
                        hr = bytes([0x06, int(self.bpm)]) if self.finger else bytes([0x04, 0])
                        diag = struct.pack("<Ib", 80000 if self.finger else 1200, -60)
                        for uuid, data in ((HR_UUID, hr), (DIAG_UUID, diag), (BATT_UUID, bytes([82]))):
                            conn.sendall(f"{uuid} {data.hex()}\n".encode())
                        self._stop.wait(self.interval)
                except OSError:
                    pass
            while not self.on and not self._stop.is_set():
                time.sleep(0.1)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video", help="file video sumber (default: gambar sintetis)")
    ap.add_argument("--audio", help="rekaman yang diputar di mikrofon dengan perintah m")
    ap.add_argument("--link", default="/tmp/fake_cam")
    ap.add_argument("--fps", type=float, default=10)
    ap.add_argument("--band-port", type=int, default=8092)
    a = ap.parse_args()
    cam, band = FakeCamera(a.link, a.fps, a.video, a.audio), FakeBand(a.band_port)
    cam.start()
    band.start()
    print(f'camera.port: {a.link}\nband.address: "tcp:127.0.0.1:{band.port}"\nketik n/h/l/f/m/b/c/r/x/q lalu Enter', flush=True)
    for line in sys.stdin:
        cmd = line.strip().lower()
        if cmd in ("n", "h", "l"):
            band.mode = {"n": "normal", "h": "high", "l": "low"}[cmd]
        elif cmd == "f":
            band.finger = not band.finger
        elif cmd == "m":
            cam.play_audio()
        elif cmd == "b":
            band.on = not band.on
        elif cmd == "c":
            cam.on = not cam.on
        elif cmd == "r":
            cam.reboot()
        elif cmd == "x":
            cam.garbage = True
        elif cmd == "q":
            break
        print(f"detak={band.mode} menempel={band.finger} band={'hidup' if band.on else 'mati'} "
              f"kamera={'hidup' if cam.on else 'mati'}", flush=True)
    cam.stop()
    cam.join(2)
    band.stop()


if __name__ == "__main__":
    main()
