"""Penjaga speaker Bluetooth (A2DP lewat PulseAudio).

- Menyambung ulang ke amplifier bila terputus (`speaker.bluetooth.reconnect_s`).
- Memastikan sink default PulseAudio = sink Bluetooth, karena bila BT putus PulseAudio diam-diam pindah ke
  sink lain (codec/HDMI) dan aplay tetap "berhasil" tanpa suara.

Butuh PulseAudio user berjalan: `loginctl enable-linger <user>` dan XDG_RUNTIME_DIR di unit systemd.
"""
from __future__ import annotations

import asyncio
import logging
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
