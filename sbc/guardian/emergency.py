"""Panggilan darurat: suara anak diteruskan ke HP orang tua, direkam sampai ada yang menjawab.

Dibuka oleh event `panic` (tombol HP anak atau tombol vest), `help_call`, dan `distress`. Tombolnya toggle: dimatikan dari
sisi anak hanya menghentikan mikrofon; panggilannya baru selesai setelah orang tua menandai kejadian itu ditangani.

Suara = G.711 µ-law 16 kHz mono ke dua arah, diteruskan tanpa diolah. Sumbernya mikrofon HP anak (dua arah) bila
tersambung, selain itu mikrofon vest (bergantian lewat TalkManager, karena speaker dan mikrofon vest berdekatan).
"""
from __future__ import annotations

import asyncio
import logging
import time
from array import array
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .audio.clips import encode_opus
from .audio.listen import encode_table
from .audio.mic import RATE
from .outputs.talk import TalkBusy, TalkUnavailable
from .outputs.telegram import TITLES

log = logging.getLogger(__name__)

TYPES = ("panic", "help_call", "distress")
QUEUE = 40              # potongan suara per pendengar; jaringan macet -> yang terlama dibuang
_decode: list[int] | None = None


def ulaw(pcm: bytes) -> bytes:
    table = encode_table()
    return bytes([table[s & 0xFFFF] for s in array("h", pcm)])


def unlaw(data: bytes) -> bytes:
    global _decode
    if _decode is None:
        _decode = []
        for b in range(256):
            u = ~b & 0xFF
            s = (((u & 0x0F) << 3) + 132 << (u >> 4 & 7)) - 132
            _decode.append(-s if u & 0x80 else s)
    return array("h", [_decode[b] for b in data]).tobytes()


@dataclass(eq=False)
class Listener:
    """Satu HP orang tua yang membuka panggilan."""
    device: dict
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=QUEUE))   # bytes = suara, dict = keadaan


@dataclass
class Call:
    ev: dict
    phone: bool                         # dibuka dari HP anak; selain itu dari vest
    near: bool                          # HP anak di dekat vest, jadi mikrofon vest mendengar hal yang sama
    began: float = field(default_factory=time.monotonic)
    on: bool = True                     # tombol di sisi anak masih menyala
    answered_by: str | None = None      # nama HP pertama yang menjawab
    talker: Listener | None = None
    listeners: list[Listener] = field(default_factory=list)
    rec: bytearray = field(default_factory=bytearray)
    recording: bool = True

    @property
    def id(self) -> str:
        return self.ev["id"]


class Emergency:
    def __init__(self, cfg, db, bus, mic=None, talk=None, store=None, telegram=None, was_notified=lambda ev_id: False):
        self.cfg, self.db, self.bus = cfg, db, bus
        self.mic, self.talk, self.store, self.telegram = mic, talk, store, telegram
        self.was_notified = was_notified
        self.call: Call | None = None
        self._phone: asyncio.Queue | None = None        # kiriman ke HP anak yang tersambung
        self._vest_mic = False
        self._tasks: set[asyncio.Task] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pressing, self._saving = asyncio.Lock(), asyncio.Lock()

    # ---- keadaan ----
    @property
    def active(self) -> bool:
        return self.call is not None

    @property
    def on(self) -> bool:
        """Dibaca juga dari thread tombol panic."""
        c = self.call
        return c is not None and c.on

    def owns(self, ev_id: str) -> bool:
        return self.call is not None and self.call.id == ev_id

    def _source(self) -> str | None:
        c = self.call
        if c is None or not c.on:
            return None
        if c.phone and self._phone is not None:
            return "phone"
        return "vest" if (not c.phone or c.near) and self.mic is not None and self.mic.live else None

    def view(self) -> dict | None:
        c = self.call
        if c is None:
            return None
        return {"id": c.id, "event": c.ev["type"], "ts": c.ev["ts"], "phase": "answered" if c.answered_by else "ringing", "on": c.on,
                "origin": "phone" if c.phone else "vest", "audio": self._source(), "answered_by": c.answered_by,
                "talker": c.talker.device["name"] if c.talker else None, "listeners": len(c.listeners),
                "recording": c.recording and c.on}

    def _changed(self) -> None:
        """Nyalakan atau matikan mikrofon sesuai kebutuhan, lalu kabari semua HP."""
        c = self.call
        wanted = c is not None and c.on and (c.recording or bool(c.listeners))
        use_vest = wanted and self._source() == "vest"
        if use_vest != self._vest_mic:
            self._vest_mic = use_vest
            (self.mic.add_listener if use_vest else self.mic.remove_listener)(self._from_vest)
        if self._phone is not None:
            _put(self._phone, {"type": "state", "on": c is not None and c.on, "send": wanted,
                               "answered_by": c.answered_by if c else None, "ended": c is None})
        if c is not None:
            v = self.view()
            for x in c.listeners:
                _put(x.queue, {"type": "state", **v, "me": "talker" if x is c.talker else "listener"})
            self.bus.publish("call", v)

    # ---- buka / tutup ----
    def on_event(self, ev: dict) -> None:
        """Bus "event"."""
        if ev["type"] not in TYPES:
            return
        if self.call is not None:
            return
        data = ev.get("data") or {}
        self._open(Call(ev, phone=data.get("source") == "phone", near=bool(data.get("near", True))))

    def _open(self, call: Call, preroll: bool = True) -> None:
        self._loop = asyncio.get_running_loop()
        self.call = call
        if preroll and self.mic is not None and self.mic.live and (not call.phone or call.near):
            pos = self.mic.position()
            call.rec += ulaw(self.mic.slice(pos - int(float(self.cfg.get("mic.clip_before_s", 10)) * RATE), pos))
        log.warning("panggilan darurat %s dibuka (%s)", call.id, "HP anak" if call.phone else "vest")
        self._changed()
        self._spawn(self._supervise(call))

    async def press(self, engine, data: dict, loc: dict | None = None) -> str | None:
        """Tombol dinyalakan. Panggilan yang masih terbuka dipakai lagi, jadi tidak ada alarm ganda."""
        async with self._pressing:                      # kiriman ulang dari HP bisa tiba saat yang pertama belum tersimpan
            c = self.call
            if c is None:
                # tanpa jeda ulang: kejadian sebelumnya sudah ditandai ditangani, jadi ini permintaan baru
                ev = await engine.emit("panic", data, force=True, loc=loc)
                return ev and ev["id"]
            if data.get("source") == "phone" and not c.phone:   # tombol vest, lalu tombol HP: suaranya pindah ke HP
                c.phone, c.near = True, bool(data.get("near"))
            if not c.on:
                c.on, c.answered_by, c.recording = True, None, True     # berdering lagi, rekamannya disambung
                c.began = time.monotonic()
                self._spawn(self._supervise(c, clip_sent=True))
            self._changed()
            return c.id

    def release(self, origin_phone: bool) -> None:
        """Tombol dimatikan dari sisi anak: mikrofon berhenti, alarm di HP orang tua tetap sampai ditandai aman."""
        c = self.call
        if c is not None and c.on and c.phone == origin_phone:
            log.info("panggilan darurat %s dimatikan dari sisi anak", c.id)
            c.on = False
            self._changed()

    def release_button_threadsafe(self) -> None:
        loop = self.bus.loop
        if loop and not loop.is_closed():
            loop.call_soon_threadsafe(self.release, False)

    def on_update(self, msg: dict) -> None:
        """Bus "event_update": ditandai ditangani = panggilan selesai."""
        if self.call is not None and msg.get("acknowledged") and msg.get("id") in (self.call.id, "*"):
            self._end("ditandai aman")

    def _end(self, why: str) -> None:
        c, v = self.call, self.view()
        log.info("panggilan darurat %s selesai: %s", c.id, why)
        c.on = False
        self._close_recording(c)
        for x in c.listeners:
            _put(x.queue, {"type": "ended"})
        self.call = None
        self._changed()
        self.bus.publish("call", {**v, "phase": "ended", "on": False, "audio": None})

    async def _supervise(self, c: Call, clip_sent: bool = False) -> None:
        """Rekaman pendek untuk Telegram, lalu batas rekaman dan batas panggilan."""
        after, limit = float(self.cfg.get("mic.clip_after_s", 10)), float(self.cfg.get("emergency.record_max_s", 300))
        began = c.began
        while self.call is c and c.began == began:
            await asyncio.sleep(0.2)
            age = time.monotonic() - began
            if not clip_sent and age >= after:
                clip_sent = True
                if c.rec:
                    self._spawn(self._save(c, bytes(c.rec), final=False))
            # dijawab, dimatikan anak, atau terlalu panjang: sisanya tidak perlu direkam
            if c.recording and clip_sent and (c.answered_by or not c.on or age >= limit):
                self._close_recording(c)
                if self.call is c:
                    self._changed()
            if age > float(self.cfg.get("emergency.max_s", 1800)) and not c.listeners:
                self._end("batas waktu")

    # ---- rekaman ----
    def _close_recording(self, c: Call) -> None:
        if c.recording:
            c.recording = False
            self._spawn(self._save(c, bytes(c.rec), final=True))

    async def _save(self, c: Call, rec: bytes, final: bool) -> None:
        if self.store is None or len(rec) < RATE:       # < 1 s
            return
        ev, missed = c.ev, final and c.answered_by is None
        try:
            async with self._saving:                    # berkasnya sama: yang pendek tidak boleh menimpa yang lengkap
                ogg = await encode_opus(rec, "mulaw")
                rel = await asyncio.to_thread(self.store.save, ogg, ev["id"], datetime.fromisoformat(ev["ts"]))
            await self.db.set_event_audio(ev["id"], rel)
            if missed:
                await self.db.merge_event_data(ev["id"], {"unanswered": True})
            self.bus.publish("event_update", {"id": ev["id"], "audio": rel})
            if missed:                                  # HP orang tua mengunduhnya sendiri
                self.bus.publish("recording", recording({**ev, "audio": rel}))
            log.info("rekaman darurat %s: %.0f s, %d KB", rel, len(rec) / RATE, len(ogg) // 1024)
        except Exception as e:
            log.warning("rekaman darurat gagal: %s", e)
            return
        if not final and self.was_notified(ev["id"]) and self.telegram and self.telegram.enabled and self.cfg.get("mic.telegram", True):
            jam = datetime.fromisoformat(ev["ts"]).strftime("%H:%M:%S")
            await self.telegram.send_clip(rel, f"Rekaman suara {jam}\n{TITLES.get(ev['type'], ev['type'])}")

    async def missed(self, days: float = 7) -> list[dict]:
        """Rekaman yang tidak dijawab, untuk HP yang mati saat kejadian."""
        since = (self.cfg.now() - timedelta(days=days)).isoformat(timespec="seconds")
        return [recording(ev) for ev in await self.db.unanswered_events(since)]

    # ---- suara dari anak ----
    def _from_vest(self, pcm: bytes, muted: bool) -> None:          # thread USB
        data = b"\xff" * (len(pcm) // 2) if muted else ulaw(pcm)
        self._loop.call_soon_threadsafe(self._from_child, data, True)

    def _from_child(self, data: bytes, vest: bool = False) -> None:
        c = self.call
        if c is None or not c.on or vest != (self._source() == "vest"):
            return
        if c.recording:
            c.rec += data
        for x in c.listeners:
            _put(x.queue, data)

    async def phone_joined(self, ev_id: str | None) -> asyncio.Queue | None:
        """HP anak membuka sambungan suara. None = kejadian itu sudah ditandai aman."""
        if ev_id and not self.owns(ev_id):
            ev = await self.db.get_event(ev_id)
            if self.call is None and ev and not ev["acknowledged"]:     # vest sempat mati: lanjutkan kejadian yang sama
                self._open(Call(ev, phone=True, near=bool(ev["data"].get("near"))), preroll=False)
            elif not self.owns(ev_id):
                return None
        if self.call is None:
            return None
        self._phone = q = asyncio.Queue(maxsize=QUEUE)
        self._changed()
        return q

    def phone_left(self, q: asyncio.Queue) -> None:
        if self._phone is q:
            self._phone = None
            self._changed()

    def phone_audio(self, data: bytes) -> None:
        self._from_child(data)

    # ---- HP orang tua ----
    def join(self, device: dict) -> Listener | None:
        if self.call is None:
            return None
        x = Listener(device)
        self.call.listeners.append(x)
        self._changed()
        return x

    def answer(self, x: Listener) -> None:
        """Yang pertama menjawab yang berbicara; berikutnya ikut mendengar sampai yang pertama pergi."""
        c = self.call
        if c is None or x not in c.listeners:
            return
        c.answered_by = c.answered_by or x.device["name"] or "Orang tua"
        if c.talker is None:
            c.talker = x
        self._changed()

    async def leave(self, x: Listener) -> None:
        c = self.call
        if c is None or x not in c.listeners:
            return
        c.listeners.remove(x)
        if c.talker is x:
            c.talker = None
        self._changed()

    def to_child(self, x: Listener, data: bytes) -> bool:
        """Suara orang tua ke HP anak. False = anak tidak memakai HP, jadi harus lewat speaker vest."""
        if self.call is None or self.call.talker is not x or self._source() != "phone":
            return False
        _put(self._phone, data)
        return True

    async def speak_start(self, x: Listener) -> str | None:
        """Tahan-untuk-bicara lewat speaker vest. Hasilnya sebab gagal, atau None."""
        if self.call is None or self.call.talker is not x:
            return "HP lain sedang berbicara"
        if self.talk is None:
            return "speaker vest tidak tersedia"
        try:
            await self.talk.start(RATE)
        except TalkBusy:
            return "speaker vest sedang dipakai"
        except (TalkUnavailable, OSError) as e:
            return f"speaker vest tidak siap: {e}"
        return None

    def _spawn(self, coro) -> None:
        t = asyncio.ensure_future(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)


def recording(ev: dict) -> dict:
    return {"id": ev["id"], "ts": ev["ts"], "title": TITLES.get(ev["type"], ev["type"]), "url": "/" + ev["audio"]}


def _put(q: asyncio.Queue, item) -> None:
    """Keadaan tidak pernah dibuang; suara yang menumpuk dibuang dari yang terlama."""
    if q.full():
        old = [q.get_nowait() for _ in range(q.qsize())]
        keep = [i for n, i in enumerate(old) if isinstance(i, dict) or n > len(old) // 4]
        for i in keep[-(QUEUE - 1):]:
            q.put_nowait(i)
    q.put_nowait(item)
