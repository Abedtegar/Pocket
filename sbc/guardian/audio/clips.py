"""Rekaman di sekitar kejadian: 10 s sebelum + 10 s sesudah dari penampung mikrofon -> Opus -> dashboard + Telegram.

Event dan notifikasinya tidak menunggu rekaman; rekaman menyusul lewat `event_update` (dan pesan suara Telegram).
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

from ..outputs.telegram import TITLES
from .mic import RATE

log = logging.getLogger(__name__)

SKIP = {"camera_offline", "band_offline", "battery_critical", "fault"}   # suara di sekitarnya tidak menjelaskan apa pun
ALWAYS = {"scream"}
JOIN_S = 5.0            # kejadian beruntun memakai rekaman yang sama
MIN_S = 1.0


def wants_clip(ev: dict) -> bool:
    return ev["type"] in ALWAYS or (int(ev.get("severity") or 0) >= 2 and ev["type"] not in SKIP)


async def encode_opus(pcm: bytes, fmt: str = "s16le") -> bytes:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", fmt, "-ar", str(RATE), "-ac", "1", "-i", "pipe:0",
        "-c:a", "libopus", "-b:a", "24k", "-application", "voip", "-f", "ogg", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(pcm), 60)
    except BaseException:
        if proc.returncode is None:
            proc.kill()
        raise
    if proc.returncode or not out:
        raise RuntimeError(f"ffmpeg: {err.decode(errors='ignore').strip()[-200:]}")
    return out


class ClipRecorder:
    def __init__(self, cfg, mic, store, db, bus, telegram=None, was_notified=lambda ev_id: False,
                 skip=lambda ev_id: False):
        self.cfg = cfg
        self.mic = mic
        self.store = store                  # MediaStore audio
        self.db = db
        self.bus = bus
        self.telegram = telegram
        self.was_notified = was_notified    # event ini dikirim ke Telegram (aksi default atau aturan)?
        self.skip = skip                    # direkam guardian/emergency.py
        self._tasks: set[asyncio.Task] = set()
        self._open: tuple[float, list[dict]] | None = None

    def on_event(self, ev: dict) -> None:
        if not wants_clip(ev) or not self.mic.live or self.skip(ev["id"]):
            return
        now = time.monotonic()
        if self._open and now - self._open[0] <= min(JOIN_S, float(self.cfg.get("mic.clip_after_s", 10))):
            self._open[1].append(ev)
            return
        self._open = (now, [ev])
        task = asyncio.ensure_future(self._record(self._open[1], self.mic.position()))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _record(self, events: list[dict], pos: int) -> None:
        before, after = (float(self.cfg.get(f"mic.clip_{k}_s", 10)) for k in ("before", "after"))
        try:
            await asyncio.sleep(after + 0.3)
            pcm = self.mic.slice(pos - int(before * RATE), pos + int(after * RATE))
            if len(pcm) < MIN_S * RATE * 2:
                return
            first = events[0]
            ogg = await encode_opus(pcm)
            rel = await asyncio.to_thread(self.store.save, ogg, first["id"], datetime.fromisoformat(first["ts"]))
            for ev in events:
                await self.db.set_event_audio(ev["id"], rel)
                self.bus.publish("event_update", {"id": ev["id"], "audio": rel})
            log.info("rekaman %s: %.0f s, %d KB", rel, len(pcm) / 2 / RATE, len(ogg) // 1024)
        except Exception as e:
            log.warning("rekaman kejadian gagal: %s", e)
            return
        sent = [ev for ev in events if self.was_notified(ev["id"])]
        if sent and self.telegram and self.telegram.enabled and self.cfg.get("mic.telegram", True):
            jam = datetime.fromisoformat(sent[0]["ts"]).strftime("%H:%M:%S")
            await self.telegram.send_clip(rel, f"Rekaman suara {jam}\n{TITLES.get(sent[0]['type'], sent[0]['type'])}")
