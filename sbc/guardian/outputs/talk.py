"""Bicara langsung (tahan-untuk-bicara) dari aplikasi orang tua ke speaker.

PCM 16-bit mono dari browser (WebSocket /ws/talk) diteruskan ke stdin `aplay` ke device speaker yang sama.
Dengan `speaker.device: pulse`, PulseAudio mencampur suara ini dengan alarm (keduanya terdengar).
Satu pembicara sekaligus; sesi berakhir saat tombol dilepas, idle `idle_s`, atau melewati `max_s`.
"""
from __future__ import annotations

import asyncio
import logging
import time

log = logging.getLogger(__name__)


class TalkBusy(Exception):
    pass


class TalkUnavailable(Exception):
    pass


class TalkManager:
    def __init__(self, cfg, state, speaker, cmd: list[str] | None = None):
        self.cfg = cfg
        self.state = state
        self.speaker = speaker
        self._cmd = cmd  # untuk test
        self._lock = asyncio.Lock()
        self.proc: asyncio.subprocess.Process | None = None
        self.started: float | None = None
        self.last_data: float | None = None
        self.bytes = 0
        self.rate = 16000

    @property
    def active(self) -> bool:
        return self.proc is not None

    @property
    def max_s(self) -> float:
        return float(self.cfg.get("talk.max_s", 120))

    @property
    def idle_s(self) -> float:
        return float(self.cfg.get("talk.idle_s", 3))

    def command(self, rate: int) -> list[str]:
        if self._cmd:
            return self._cmd
        device = self.speaker.device if self.speaker else self.cfg.get("speaker.device", "default")
        buf_us = int(float(self.cfg.get("talk.buffer_ms", 120)) * 1000)
        return ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(rate), "-c", "1", "-D", device, "-B", str(buf_us)]

    async def start(self, rate: int = 16000) -> None:
        if self._lock.locked() or self.proc is not None:
            raise TalkBusy("sedang dipakai orang lain")
        await self._lock.acquire()
        try:
            if self.speaker is not None and not self.speaker.enabled:
                raise TalkUnavailable("speaker nonaktif")
            if self.speaker is not None and self.speaker.bt is not None:
                st = await asyncio.to_thread(self.speaker.bt.ensure, False)
                if not st.get("ok"):
                    raise TalkUnavailable(st.get("error") or "speaker Bluetooth tidak siap")
            if self.speaker is not None:
                await asyncio.to_thread(self.speaker.apply_volume)
            self.rate = rate if rate in (8000, 16000, 22050, 24000, 44100, 48000) else 16000
            self.proc = await asyncio.create_subprocess_exec(
                *self.command(self.rate), stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        except BaseException:
            self.proc = None
            self._lock.release()
            raise
        self.started = self.last_data = time.monotonic()
        self.bytes = 0
        self.state.update("talk", active=True, since=time.time())
        # LED cyan: anak tahu orang tua sedang bicara (alarm tetap lebih prioritas)
        self.state.update("led_override", color="cyan", pattern="solid", until=time.time() + self.max_s + 5)
        log.info("bicara langsung dimulai (%d Hz)", self.rate)

    async def feed(self, data: bytes) -> bool:
        """Teruskan PCM ke aplay. Return False bila sesi harus berakhir."""
        if self.proc is None or self.proc.stdin is None:
            return False
        if self.expired():
            return False
        if len(data) > 64 * 1024:
            data = data[:64 * 1024]
        try:
            self.proc.stdin.write(data)
            await asyncio.wait_for(self.proc.stdin.drain(), 2)
        except (BrokenPipeError, ConnectionResetError, asyncio.TimeoutError):
            log.warning("aplay bicara langsung berhenti")
            return False
        self.last_data = time.monotonic()
        self.bytes += len(data)
        return True

    def expired(self) -> bool:
        if self.started is None:
            return True
        now = time.monotonic()
        return now - self.started > self.max_s or now - (self.last_data or now) > self.idle_s

    async def stop(self) -> dict:
        proc, self.proc = self.proc, None
        info = {"duration_s": 0.0, "audio_s": 0.0, "error": None}
        if proc is not None:
            info["duration_s"] = round(time.monotonic() - (self.started or time.monotonic()), 1)
            info["audio_s"] = round(self.bytes / 2 / self.rate, 1)
            try:
                if proc.stdin and not proc.stdin.is_closing():
                    proc.stdin.close()
                await asyncio.wait_for(proc.wait(), 2 + float(self.cfg.get("talk.buffer_ms", 120)) / 1000)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
            if proc.returncode not in (0, -9, None) and proc.stderr:
                err = (await proc.stderr.read()).decode(errors="ignore").strip()
                if err:
                    info["error"] = err[-200:]
                    log.warning("aplay bicara langsung: %s", info["error"])
            log.info("bicara langsung selesai: %.1f s (%.1f s audio)", info["duration_s"], info["audio_s"])
            self.state.update("talk", active=False, since=None)
            ov = self.state.get("led_override")
            if ov.get("color") == "cyan":
                self.state.update("led_override", until=0)
        self.started = None
        if self._lock.locked():
            self._lock.release()
        return info
