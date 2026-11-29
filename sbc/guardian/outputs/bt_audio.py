"""Penjaga speaker Bluetooth (A2DP lewat PulseAudio).

- Menyambung ulang ke amplifier bila terputus (`speaker.bluetooth.reconnect_s`).
- Memastikan sink default PulseAudio = sink Bluetooth, karena bila BT putus PulseAudio diam-diam pindah ke
  sink lain (codec/HDMI) dan aplay tetap "berhasil" tanpa suara.

Butuh PulseAudio user berjalan: `loginctl enable-linger <user>` dan XDG_RUNTIME_DIR di unit systemd.
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
import struct
import subprocess
import threading
import time

log = logging.getLogger(__name__)


class BtAudio:
    def __init__(self, mac: str, reconnect_s: float = 15.0):
        self.mac = mac.upper()
        self.reconnect_s = reconnect_s
        self._tag = self.mac.replace(":", "_")
        self._lock = threading.Lock()
        self.status: dict = {"mac": self.mac}
        self._last_ok: bool | None = None

    @staticmethod
    def _run(cmd: list[str], timeout: float = 5.0) -> subprocess.CompletedProcess:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

    def is_connected(self) -> bool:
        r = self._run(["bluetoothctl", "info", self.mac])
        return r.returncode == 0 and "Connected: yes" in r.stdout

    def connect(self) -> bool:
        try:
            r = self._run(["bluetoothctl", "connect", self.mac], timeout=20)
        except subprocess.TimeoutExpired:
            return False
        return "Connection successful" in r.stdout or self.is_connected()

    def find_sink(self) -> str | None:
        r = self._run(["pactl", "list", "short", "sinks"])
        if r.returncode != 0:
            raise RuntimeError((r.stderr or "pactl gagal").strip() + " (PulseAudio tidak berjalan?)")
        for line in r.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) > 1 and "bluez" in parts[1] and self._tag in parts[1]:
                return parts[1]
        return None

    def default_sink(self) -> str:
        return self._run(["pactl", "get-default-sink"]).stdout.strip()

    def ensure(self, connect: bool = True) -> dict:
        """Pastikan BT tersambung dan jadi sink default. Return status {ok, connected, sink, default_sink, error}."""
        with self._lock:
            st = {"mac": self.mac, "ok": False, "connected": False, "sink": None, "default_sink": None,
                  "error": None, "ts": time.time()}
            try:
                st["connected"] = self.is_connected()
                if not st["connected"] and connect:
                    st["connected"] = self.connect()
                if not st["connected"]:
                    st["error"] = f"amplifier Bluetooth {self.mac} tidak tersambung (nyala? sedang tersambung ke perangkat lain?)"
                else:
                    sink = None
                    for _ in range(10):  # sink A2DP muncul beberapa detik setelah connect
                        sink = self.find_sink()
                        if sink:
                            break
                        time.sleep(0.5)
                    st["sink"] = sink
                    if not sink:
                        st["error"] = "tersambung tapi sink A2DP tidak muncul di PulseAudio"
                    else:
                        if self.default_sink() != sink:
                            self._run(["pactl", "set-default-sink", sink])
                        st["default_sink"] = self.default_sink()
                        st["ok"] = st["default_sink"] == sink
                        if not st["ok"]:
                            st["error"] = f"gagal menjadikan {sink} sink default"
            except FileNotFoundError as e:
                st["error"] = f"perintah tidak ditemukan: {e.filename}"
            except Exception as e:
                st["error"] = str(e)
            self.status = st
            if st["ok"] != self._last_ok:
                if st["ok"]:
                    log.info("speaker Bluetooth siap: %s", st["sink"])
                else:
                    log.warning("speaker Bluetooth bermasalah: %s", st["error"])
                self._last_ok = st["ok"]
            return st

    async def run(self) -> None:
        while True:
            await asyncio.to_thread(self.ensure, True)
            await asyncio.sleep(self.reconnect_s)


class BtKeepalive(threading.Thread):
    """Stream hampir-sunyi terus-menerus ke sink Bluetooth agar tidak pernah di-suspend.

    PulseAudio (module-suspend-on-idle) men-suspend sink setelah ±5 s hening; saat suara berikutnya diputar,
    transport A2DP dibuka ulang dan amplifier butuh waktu bangun sehingga awal suara terpotong. Stream ini
    menjaga sink tetap RUNNING. `level_lsb` > 0 menambah derau acak ±level (16-bit, 1 = ±-90 dBFS, tak terdengar)
    untuk amplifier yang mematikan diri saat menerima nol digital murni.
    """

    RATE = 44100
    CHUNK_S = 0.1

    def __init__(self, bt: BtAudio, level_lsb: int = 1, check_s: float = 2.0):
        super().__init__(name="bt_keepalive", daemon=True)
        self.bt = bt
        self.level_lsb = max(0, int(level_lsb))
        self.check_s = check_s
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._sink: str | None = None
        self.status: dict = {"running": False, "sink": None, "error": None}

    def _chunk(self) -> bytes:
        n = int(self.RATE * self.CHUNK_S) * 2  # stereo
        if self.level_lsb == 0:
            return b"\0\0" * n
        lv = self.level_lsb
        return struct.pack(f"<{n}h", *(random.randint(-lv, lv) for _ in range(n)))

    def _start(self, sink: str) -> None:
        env = {**os.environ, "PULSE_SINK": sink}  # libpulse memakai sink ini, bukan sink default
        self._proc = subprocess.Popen(
            ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(self.RATE), "-c", "2", "-D", "pulse"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
        self._sink = sink
        log.info("keepalive speaker Bluetooth aktif ke %s", sink)

    def _kill(self) -> None:
        if self._proc is not None:
            try:
                self._proc.kill()
                self._proc.wait(timeout=2)
            except Exception:
                pass
        self._proc, self._sink = None, None

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        chunks = [self._chunk() for _ in range(10)]  # derau acak dibuat sekali, diputar bergiliran
        i, next_check = 0, 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= next_check:
                next_check = now + self.check_s
                st = self.bt.status
                sink = st.get("sink") if st.get("ok") else None
                if self._proc is not None and (self._proc.poll() is not None or sink != self._sink):
                    # aplay mati, BT putus, atau sink berganti (stream lama dipindah PulseAudio ke sink lain)
                    if self._proc.poll() is not None:
                        err = (self._proc.stderr.read() or b"").decode(errors="ignore").strip()
                        self.status["error"] = err or f"aplay exit {self._proc.returncode}"
                        log.warning("keepalive speaker Bluetooth berhenti: %s", self.status["error"])
                    self._kill()
                if self._proc is None and sink:
                    try:
                        self._start(sink)
                        self.status["error"] = None
                    except FileNotFoundError:
                        self.status["error"] = "aplay tidak ditemukan"
                        log.error("keepalive: aplay tidak ditemukan")
                        return
                self.status.update(running=self._proc is not None, sink=self._sink)
            if self._proc is None:
                self._stop.wait(0.5)
                continue
            try:
                self._proc.stdin.write(chunks[i])  # blocking: aplay mengatur laju sesuai waktu nyata
                self._proc.stdin.flush()
                i = (i + 1) % len(chunks)
            except (BrokenPipeError, OSError, ValueError):
                next_check = 0.0
                self._stop.wait(0.5)
        self._kill()
        self.status.update(running=False, sink=None)
