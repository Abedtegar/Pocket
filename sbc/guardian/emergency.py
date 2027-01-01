"""Panggilan darurat: suara anak diteruskan ke HP orang tua, direkam sampai ada yang menjawab.

Dibuka oleh event `panic` (tombol HP anak atau tombol vest), `help_call`, dan `distress`. Tombolnya toggle: dimatikan dari
sisi anak hanya menghentikan mikrofon; panggilannya baru selesai setelah orang tua menandai kejadian itu ditangani.
Tombol yang ditekan saat panggilan mati atau dibuka suara selalu menjadi event `panic` baru (notifikasi dan lokasi baru).
Tombol hanya mematikan panggilan yang dinyalakannya sendiri. Penjawab pergi tanpa menandai aman: direkam lagi saat itu juga,
dan semua HP berdering lagi setelah `emergency.reanswer_s`.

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
PHONE_SILENT_S = 4.0    # HP anak tersambung tetapi tidak mengirim suara (izin mikrofon dicabut) -> mikrofon vest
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
    by: str = "phone"                   # yang menyalakan: "phone", "button" (tombol vest), atau "voice"
    began: float = field(default_factory=time.monotonic)
    on: bool = True                     # tombol di sisi anak masih menyala
    answered_by: str | None = None      # nama HP pertama yang menjawab
    talker: Listener | None = None
    listeners: list[Listener] = field(default_factory=list)
    rec: bytearray = field(default_factory=bytearray)
    recording: bool = True
    clip_sent: bool = False             # rekaman pendek untuk Telegram sudah disimpan
    left: float | None = None           # kapan pendengar terakhir pergi tanpa menandai aman
    ring: int = 1                       # naik setiap berdering lagi; HP yang mendiamkan sirenenya ikut berbunyi lagi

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
        self._phone_heard = 0.0
        self._wanted = False
        self._told: str | None = None                   # sumber suara yang terakhir dikabarkan
        self._vest_mic = False
        self._tasks: set[asyncio.Task] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pressing, self._saving = asyncio.Lock(), asyncio.Lock()

    # ---- keadaan ----
    @property
    def on(self) -> bool:
        """Panggilan menyala, jadi suara anak didengar atau direkam. Dibaca juga dari thread lain."""
        c = self.call
        return c is not None and c.on

    @property
    def button_on(self) -> bool:
        """Dinyalakan tombol vest, jadi tombol itu boleh mematikannya. Dibaca dari thread tombol."""
        c = self.call
        return c is not None and c.on and c.by == "button"

    def owns(self, ev_id: str) -> bool:
        return self.call is not None and self.call.id == ev_id

    def _source(self) -> str | None:
        c = self.call
        if c is None or not c.on:
            return None
        vest = (not c.phone or c.near) and self.mic is not None and self.mic.live
        if c.phone and self._phone is not None and not (vest and self._wanted and time.monotonic() - self._phone_heard > PHONE_SILENT_S):
            return "phone"
        return "vest" if vest else None

    def view(self) -> dict | None:
        c = self.call
        if c is None:
            return None
        return {"id": c.id, "event": c.ev["type"], "ts": c.ev["ts"], "phase": "answered" if c.answered_by else "ringing", "on": c.on,
                "ring": c.ring, "origin": "phone" if c.phone else "vest", "audio": self._source(), "answered_by": c.answered_by,
                "talker": c.talker.device["name"] if c.talker else None, "listeners": len(c.listeners),
                "recording": c.recording and c.on}

    def _changed(self, why: str | None = None) -> None:
        """Nyalakan atau matikan mikrofon sesuai kebutuhan, lalu kabari semua HP."""
        c = self.call
        wanted = c is not None and c.on and (c.recording or bool(c.listeners))
        if wanted and not self._wanted:
            self._phone_heard = time.monotonic()        # HP baru disuruh menyalakan mikrofon
        self._wanted, self._told = wanted, self._source()
        use_vest = wanted and self._told == "vest"
        if use_vest != self._vest_mic:
            self._vest_mic = use_vest
            (self.mic.add_listener if use_vest else self.mic.remove_listener)(self._from_vest)
        if self._phone is not None:
            # "didengar" hanya bila penjawabnya masih ada di sambungan
            _put(self._phone, {"type": "state", "on": c is not None and c.on, "send": wanted,
                               "answered_by": c.answered_by if c and c.listeners else None, "ended": c is None, "why": why})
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
        old = self.call
        if old is not None and old.on and not (old.by == "voice" and ev["type"] == "panic"):
            return                                      # sudah didengar atau direkam
        self._open(_call(ev))

    def _open(self, call: Call, preroll: bool = True) -> None:
        self._loop = asyncio.get_running_loop()
        old, self.call = self.call, call
        if old is not None:                             # digantikan kejadian baru: yang sedang mendengar tidak diputus
            old.on = False
            self._close_recording(old)
            if old.listeners:
                call.listeners, call.talker, call.answered_by = old.listeners, old.talker, old.answered_by
        if preroll and self.mic is not None and self.mic.live and (not call.phone or call.near):
            pos = self.mic.position()
            call.rec += ulaw(self.mic.slice(pos - int(float(self.cfg.get("mic.clip_before_s", 10)) * RATE), pos))
        log.warning("panggilan darurat %s dibuka (%s)", call.id, "HP anak" if call.phone else "vest")
        self._changed()
        self._spawn(self._supervise(call))

    async def press(self, engine, data: dict, loc: dict | None = None) -> str | None:
        """Tombol ditekan. Hanya panggilan yang sudah dinyalakan tombol dipakai lagi, selain itu kejadian baru."""
        async with self._pressing:                      # kiriman ulang dari HP bisa tiba saat yang pertama belum tersimpan
            c = self.call
            if c is None or not c.on or c.by == "voice":
                ev = await engine.emit("panic", data, force=True, loc=loc)      # dibuka lewat on_event
                return ev and ev["id"]
            if data.get("source") == "phone" and not c.phone:   # tombol vest, lalu tombol HP: suaranya pindah ke HP
                c.phone, c.near, c.by = True, bool(data.get("near")), "phone"
                self._changed()
            return c.id

    def release(self, by: str) -> None:
        """Tombol dimatikan dari sisi anak: mikrofon berhenti, alarm di HP orang tua tetap sampai ditandai aman."""
        c = self.call
        if c is not None and c.on and c.by == by:
            log.info("panggilan darurat %s dimatikan dari sisi anak", c.id)
            c.on = False
            self._changed()
            self._spawn(self.db.merge_event_data(c.id, {"off": True}))

    def release_button_threadsafe(self) -> None:
        loop = self.bus.loop
        if loop and not loop.is_closed():
            loop.call_soon_threadsafe(self.release, "button")

    async def resume(self) -> None:
        """Setelah vest hidup lagi: panggilan terakhir yang belum ditandai aman dibuka lagi, supaya sirene orang tua tidak berhenti."""
        ev = await self.db.last_event(TYPES)
        if ev is None or ev["acknowledged"] or self.call is not None:
            return
        age = (self.cfg.now() - datetime.fromisoformat(ev["ts"])).total_seconds()
        if age > float(self.cfg.get("emergency.max_s", 1800)):      # negatif = jam vest mundur setelah mati listrik: dianggap baru
            return
        call = _call(ev)
        call.on, call.clip_sent = not ev["data"].get("off"), True
        call.recording = call.on
        call.answered_by = None if call.on else ev["data"].get("answered_by")     # sudah dijawab lalu dimatikan anak: tidak berdering
        self._open(call, preroll=False)

    def on_update(self, msg: dict) -> None:
        """Bus "event_update": ditandai ditangani = panggilan selesai."""
        if self.call is not None and msg.get("acknowledged") and msg.get("id") in (self.call.id, "*"):
            self._end("ack")

    def _end(self, why: str) -> None:
        """`why`: "ack" = ditandai aman, "timeout" = terlalu lama tanpa ada yang mendengar."""
        c, v = self.call, self.view()
        log.info("panggilan darurat %s selesai: %s", c.id, why)
        c.on = False
        self._close_recording(c)
        for x in c.listeners:
            _put(x.queue, {"type": "ended"})
        self.call = None
        self._changed(why)
        self.bus.publish("call", {**v, "phase": "ended", "on": False, "audio": None})

    async def _supervise(self, c: Call) -> None:
        """Rekaman pendek untuk Telegram, batas rekaman dan panggilan, dan berdering lagi bila penjawabnya pergi."""
        after, limit = float(self.cfg.get("mic.clip_after_s", 10)), float(self.cfg.get("emergency.record_max_s", 300))
        while self.call is c:
            await asyncio.sleep(0.2)
            if self.call is not c:
                return
            now = time.monotonic()
            age, changed = now - c.began, c.on and self._source() != self._told
            if not c.clip_sent and age >= after:
                c.clip_sent = True
                if c.rec:
                    self._spawn(self._save(c, bytes(c.rec), final=False))
            if c.left and now - c.left >= float(self.cfg.get("emergency.reanswer_s", 10)):
                c.left = None
                if c.on:
                    log.warning("panggilan darurat %s: penjawab pergi, berdering lagi", c.id)
                    c.answered_by, c.ring, changed = None, c.ring + 1, True
            # dijawab, dimatikan anak, atau terlalu panjang: sisanya tidak perlu direkam
            if c.recording and c.clip_sent and ((c.answered_by and c.listeners) or not c.on or age >= limit):
                self._close_recording(c)
                changed = True
            if age > float(self.cfg.get("emergency.max_s", 1800)) and not c.listeners:
                self._end("timeout")
            elif changed:
                self._changed()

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
                call = _call(ev)
                call.clip_sent = True
                self._open(call, preroll=False)
            elif not self.owns(ev_id):
                return None
        if self.call is None:
            return None
        self._phone, self._phone_heard = asyncio.Queue(maxsize=QUEUE), time.monotonic()
        q = self._phone
        self._changed()
        return q

    def phone_left(self, q: asyncio.Queue) -> None:
        if self._phone is q:
            self._phone = None
            self._changed()

    def phone_audio(self, data: bytes) -> None:
        self._phone_heard = time.monotonic()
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
        c.left = None
        if c.answered_by is None:
            c.answered_by = x.device["name"] or "Orang tua"
            self._spawn(self.db.merge_event_data(c.id, {"answered_by": c.answered_by}))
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
        if c.on and c.answered_by and not c.listeners:      # belum ditandai aman: jangan ada suara yang hilang
            c.left = c.began = time.monotonic()
            c.recording = True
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


def _call(ev: dict) -> Call:
    data = ev.get("data") or {}
    by = data.get("source") if ev["type"] == "panic" else "voice"
    return Call(ev, phone=by == "phone", near=bool(data.get("near", True)), by=by if by in ("phone", "voice") else "button")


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
