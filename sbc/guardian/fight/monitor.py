"""Dari kamera ke event perkelahian: `fight` (catatan + foto), lalu `distress` (alarm + klip) bila ada tanda bahaya lain.

Thread ini mengambil gambar terbaru 5 kali per detik dan meminta proses model menilainya. Keputusan (skor, tanda bahaya lain,
klip) dibuat di event loop, jadi alarm tetap bisa berbunyi saat mikrofon mati dan tidak balapan dengan alarm suara.
Gambar hanya ada di RAM; yang ditulis ke kartu SD hanya klip yang menjadi bagian alarm. Klip tidak dikirim ke Telegram.
"""
from __future__ import annotations

import asyncio
import logging
import math
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from ..audio.monitor import HR_FRESH_S
from ..emergency import TYPES
from ..sysinfo import cpu_temp_c
from ..vision.worker import WorkerError
from .logic import FightFilter, FightFusion, SecondScore
from .worker import FightWorker

log = logging.getLogger(__name__)

MODE_KEY = "fight_mode"
NO_PHONE = "Belum bisa dipilih, karena HP belum bisa menjalankan deteksi perkelahian. Untuk sekarang pilih Vest."
MODES = {"mati": None, "vest": None, "hp": NO_PHONE, "gabungan": NO_PHONE}      # pilihan -> sebab belum bisa dipilih
TEMP_EVERY_S = 5.0
CAMERA_S = 3.0          # tanpa gambar selama ini = kamera mati
CLIP_FPS = 15
SAME_S = 10.0           # tidak terlihat selama ini = perkelahian berikutnya adalah kejadian baru


@dataclass
class Clip:
    end: float
    frames: list[tuple[float, bytes]] = field(default_factory=list)


class FrameRing:
    """Gambar beberapa detik terakhir di RAM. Diisi thread kamera, dibaca thread lain."""

    def __init__(self, keep_s: float):
        self.keep_s = keep_s
        self.frames: deque[tuple[float, bytes]] = deque()
        self._open: list[Clip] = []         # potongan yang masih menunggu gambar sesudahnya
        self._lock = threading.Lock()

    def push(self, jpeg: bytes, t: float) -> None:
        with self._lock:
            self.frames.append((t, jpeg))
            while self.frames[0][0] < t - self.keep_s:
                self.frames.popleft()
            self._open = [c for c in self._open if t <= c.end]
            for c in self._open:
                c.frames.append((t, jpeg))

    def latest(self) -> tuple[float, bytes] | None:
        with self._lock:
            return self.frames[-1] if self.frames else None

    def cut(self, start: float, before: float, after: float) -> Clip:
        """Potongan di sekitar `start`; sisanya menyusul dari gambar yang belum datang."""
        with self._lock:
            clip = Clip(start + after, [f for f in self.frames if start - before <= f[0] <= start + after])
            self._open.append(clip)
            return clip

    def waiting(self, now: float) -> bool:
        """Masih ada potongan yang menunggu gambar sesudahnya."""
        with self._lock:
            return any(now <= c.end for c in self._open)

    def clear(self) -> None:
        with self._lock:
            self.frames.clear()
            self._open = []


def turn_filter(pre) -> str:
    """Filter ffmpeg yang memutar dan membalik klip seperti gambar di dashboard (Preprocessor.apply)."""
    if pre is None or not pre.enabled:
        return "null"
    turn = {90: ["transpose=clock"], 180: ["hflip", "vflip"], 270: ["transpose=cclock"]}.get(pre.rotate, [])
    return ",".join(turn + {"h": ["hflip"], "v": ["vflip"]}.get(pre.flip, [])) or "null"


async def encode_mp4(frames: list[tuple[float, bytes]], turn: str = "null") -> bytes:
    """H.264 dengan waktu sebenarnya: tiap 1/15 s memakai gambar terakhir yang sudah datang saat itu."""
    t0, n, steady = frames[0][0], 0, []
    for k in range(round((frames[-1][0] - t0) * CLIP_FPS) + 1):
        while n + 1 < len(frames) and frames[n + 1][0] - t0 <= k / CLIP_FPS + 1e-3:
            n += 1
        steady.append(frames[n][1])
    with tempfile.TemporaryDirectory() as d:        # mp4 yang bisa langsung diputar butuh berkas, bukan pipa
        out = Path(d) / "klip.mp4"
        proc = await asyncio.create_subprocess_exec(
            "nice", "-n", "15", "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg",
            "-framerate", str(CLIP_FPS), "-i", "pipe:0", "-vf", turn, "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
            "-pix_fmt", "yuv420p", "-threads", "1", "-movflags", "+faststart", str(out),
            stdin=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            _, err = await asyncio.wait_for(proc.communicate(b"".join(steady)), 120)
        except BaseException:
            if proc.returncode is None:
                proc.kill()
            raise
        if proc.returncode or not out.exists():
            raise RuntimeError(f"ffmpeg: {err.decode(errors='ignore').strip()[-200:]}")
        return out.read_bytes()


class FightMonitor(threading.Thread):
    def __init__(self, cfg, state, bus, db, reader, engine, emergency, store, weapon_at: Callable[[], float] = lambda: 0.0,
                 preprocess: Callable = lambda: None, worker=None, read_temp: Callable[[], float | None] = cpu_temp_c):
        super().__init__(name="perkelahian", daemon=True)
        self.cfg, self.state, self.bus, self.db, self.reader = cfg, state, bus, db, reader
        self.engine, self.emergency, self.store = engine, emergency, store
        self.weapon_at, self.preprocess, self.read_temp = weapon_at, preprocess, read_temp
        self.worker = worker or FightWorker(cfg.section("fight"), cfg.base_dir, self._ready)
        self.mode = "mati"
        # cukup untuk bagian "sebelum" ditambah waktu saringan; 1 s lagi untuk skor yang baru keluar setelah detiknya lewat
        self.ring = FrameRing(self._num("clip_before_s", 5) + self._num("window", 5) + 1)
        self._halt, self._wake = threading.Event(), threading.Event()
        # dipakai thread
        self._attached: float | None = None         # sejak kapan menerima gambar
        self._model_error: str | None = None
        self._hot, self._temp_next = False, 0.0
        self._seconds = SecondScore(self._num("gap_s", 1))
        self._done, self._last_t, self._fps = 0.0, 0.0, 0.0
        # dipakai event loop
        self._tasks: set[asyncio.Task] = set()
        self._alarm: tuple[float, dict] | None = None       # panggilan darurat terakhir: (monotonic, event)
        self._forget()
        bus.on("event", self._on_event)

    def _num(self, key: str, default: float) -> float:
        return float(self.cfg.get(f"fight.{key}", default))

    # ---- pengaturan (event loop) ----
    def view(self) -> dict:
        return {"mode": self.mode, "modes": [{"id": m, "ok": why is None, "why": why} for m, why in MODES.items()]}

    async def load(self) -> None:
        mode = await self.db.get_setting(MODE_KEY, "mati")
        self.set_mode(mode if mode in MODES and MODES[mode] is None else "mati")

    def set_mode(self, mode: str) -> None:
        if mode != self.mode:
            log.info("deteksi perkelahian: %s", mode)
            self.mode, self._model_error = mode, None
            self._forget()
            self._idle("Deteksi perkelahian sedang dinyalakan." if mode != "mati" else None)
        self._wake.set()

    def _forget(self) -> None:
        self.ring.clear()
        self.filter, self.fusion = FightFilter(), FightFusion(self._num("window_s", 30))
        self.clip: Clip | None = None               # calon klip perkelahian terbaru
        self._clip_at = 0.0                         # kapan perkelahian itu terakhir terlihat
        self._seen = -math.inf                      # kapan perkelahian terakhir terlihat, juga yang sudah beralarm
        self._alarmed = False                       # perkelahian yang sekarang sudah menjadi bagian alarm
        self._weapon = self.weapon_at()

    def stop(self) -> None:
        self._halt.set()
        self._wake.set()

    # ---- thread ----
    def _ready(self, error: str | None) -> None:
        self._model_error = error

    def _on_frame(self, jpeg: bytes, _ts: float) -> None:       # thread USB; jam vest bisa melompat, jadi bukan _ts
        if self.mode != "mati":
            self.ring.push(jpeg, time.monotonic())

    def _idle(self, why: str | None) -> None:
        self.state.update("fight", mode=self.mode, active=False, why=why, prob=None, fps=0.0, ms=None)

    def _blocked(self, now: float) -> str | None:
        """Sebab deteksi berhenti walau dinyalakan, untuk orang tua."""
        if self.state.value("recorder", "active"):
            return "Berhenti sementara, karena vest sedang merekam data latih."
        if now >= self._temp_next:
            self._temp_next = now + TEMP_EVERY_S
            temp = self.read_temp()
            if temp is not None:
                self._hot = temp >= self._num("stop_c", 68) or (self._hot and temp > self._num("resume_c", 64))
        if self._hot:
            return "Berhenti sementara, karena vest panas. Deteksi benda tajam tetap berjalan."
        if not self.cfg.path(str(self.cfg.get("fight.model"))).is_file():
            return "Model deteksi perkelahian belum dipasang di vest."
        if self._model_error:
            return "Model deteksi perkelahian tidak bisa dimuat."
        last = self.ring.latest()
        if now - max(self._attached or now, last[0] if last else 0.0) > CAMERA_S:
            return "Kamera vest tidak mengirim gambar."
        return None

    def _attach(self, on: bool) -> None:
        if on == (self._attached is not None):
            return
        self._attached = time.monotonic() if on else None
        (self.reader.add_frame_callback if on else self.reader.remove_frame_callback)(self._on_frame)
        if not on:
            self.ring.clear()

    def _step(self) -> float:
        """Satu putaran; hasilnya lama menunggu sebelum putaran berikutnya."""
        now, off = time.monotonic(), self.mode == "mati"
        # klip yang belum lengkap diselesaikan dulu sebelum kamera dipakai merekam data latih
        self._attach(not off and (not self.state.value("recorder", "active") or self.ring.waiting(now)))
        why = None if off else self._blocked(now)
        if off or why:
            self.worker.close()
            self._seconds.clear()
            self._done = self._fps = 0.0
            self._idle(why)
            return 1.0 if off else 0.2
        frame = self.ring.latest()
        if frame is None or frame[0] == self._last_t:
            return 0.02
        self._last_t = t = frame[0]
        res = self.worker.process(frame[1], t)
        if self.mode == "mati":
            return 0
        done = time.monotonic()
        if self._done:
            inst = 1.0 / max(1e-3, done - self._done)
            self._fps = inst if self._fps == 0 else 0.8 * self._fps + 0.2 * inst
        self._done = done
        self.state.update("fight", active=True, why=None, prob=round(res["prob"], 2), fps=round(self._fps, 1), ms=round(res["ms"], 1))
        if not res["warm"]:
            self._seconds.clear()
        elif (score := self._seconds.add(t, res["prob"])) and self.bus.loop and not self.bus.loop.is_closed():
            self.bus.loop.call_soon_threadsafe(self.on_score, *score)
        return max(0.0, now + 1.0 / max(0.1, self._num("fps", 5)) - done)

    def run(self) -> None:
        while not self._halt.is_set():
            try:
                wait = self._step()
            except WorkerError:                     # dicatat worker; dinyalakan lagi otomatis
                self._idle("Deteksi perkelahian terhenti dan sedang dinyalakan lagi.")
                wait = 1.0
            except Exception as e:                  # gambar rusak, atau model bermasalah (_blocked menjelaskannya)
                log.warning("deteksi perkelahian: %s", e)
                wait = 0.2
            if self._wake.wait(wait):
                self._wake.clear()
        self._attach(False)
        self.worker.close()

    # ---- keputusan (event loop) ----
    def _on_event(self, ev: dict) -> None:
        if ev["type"] in TYPES:
            self._alarm = (time.monotonic(), ev)

    def on_sound(self, type_: str) -> None:
        """Hasil deteksi suara, juga yang event-nya tertahan cooldown. `distress` dan `help_call` membunyikan alarmnya sendiri."""
        self.fusion.sign("scream", time.monotonic())
        if type_ == "scream":
            self.tick()

    def on_score(self, t: float, score: float) -> None:
        if self.mode == "mati":
            return
        start = self.filter.add(t, score, self._num("threshold", 0.5), int(self._num("need", 3)), int(self._num("window", 5)))
        if start is None:
            return
        now = time.monotonic()
        if now - self._seen > SAME_S:               # perkelahian baru: klipnya dihitung dari awalnya
            self._alarmed = False
            self.clip = self.ring.cut(start, self._num("clip_before_s", 5), self._num("clip_after_s", 5))
        self._seen = now
        if not self._alarmed:                       # selama masih terlihat, tanda bahaya lain tetap ditunggu
            self._clip_at = now
            self.fusion.fight(now)
        self._spawn(self._note(score))

    async def _note(self, score: float) -> None:
        """Catatan di Riwayat. Cooldown-nya hanya menahan catatan ini, tidak menahan alarmnya."""
        await self.engine.emit("fight", {"score": round(score, 2)})
        self.tick()

    async def watch(self) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                self.tick()
            except Exception:
                log.exception("gabungan tanda perkelahian gagal")

    def tick(self) -> None:
        if self.mode == "mati":
            return
        now = time.monotonic()
        hr = self.state.live_hr(HR_FRESH_S)
        if hr and hr.get("finger") and (hr.get("bpm") or 0) >= float(self.cfg.get("heart_rate.high_bpm", 120)):
            self.fusion.sign("hr", now)
        if (weapon := self.weapon_at()) != self._weapon:
            self._weapon = weapon
            self.fusion.sign("weapon", now)
        if self.clip is not None and now - self._clip_at > self._num("hold_s", 30):
            self.clip = None
        alarm_at = self._alarm[0] if self._alarm else None
        started = self.engine.started_at(*TYPES)
        if started > (alarm_at or 0.0) and now - started <= self.fusion.window_s:
            return                                  # panggilan darurat lain sedang disimpan; sesudahnya klip dilampirkan ke sana
        sign = self.fusion.update(now, now if self.emergency.on else alarm_at)
        if sign is None:
            return
        clip, self.clip, self._alarmed = self.clip, None, True
        if sign == "join":
            self._spawn(self._save(self.emergency.call.ev if self.emergency.on else self._alarm[1], clip))
        else:
            self._spawn(self._sound_alarm(sign, clip))

    async def _sound_alarm(self, sign: str, clip: Clip | None) -> None:
        # force: yang menahan hanya panggilan darurat dalam window_s (FightFusion), bukan cooldown `distress` yang lebih lama
        ev = await self.engine.emit("distress", {"cause": "fight", "with": sign}, force=True)
        await self._save(ev, clip)

    async def _save(self, ev: dict, clip: Clip | None) -> None:
        """Calon klip -> MP4 milik `ev`, menyusul lewat `event_update`."""
        if clip is None:
            return
        await asyncio.sleep(max(0.0, clip.end + 0.3 - time.monotonic()))
        frames = list(clip.frames)
        if len(frames) < 2 or ((await self.db.get_event(ev["id"])) or {}).get("video"):     # klip pertama yang disimpan
            return
        try:
            mp4 = await encode_mp4(frames, turn_filter(self.preprocess()))
            rel = await asyncio.to_thread(self.store.save, mp4, ev["id"], datetime.fromisoformat(ev["ts"]))
            await self.db.set_event_video(ev["id"], rel)
            self.bus.publish("event_update", {"id": ev["id"], "video": rel})
            log.info("klip %s: %.0f s, %d KB", rel, frames[-1][0] - frames[0][0], len(mp4) // 1024)
        except Exception as e:
            log.warning("klip perkelahian gagal: %s", e)

    def _spawn(self, coro) -> None:
        t = asyncio.ensure_future(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
