"""WebSocket /ws (dashboard): `status` 1 Hz, `event` / `event_update`, dan `dets` (kotak deteksi, real-time).

/ws/alarm: hanya alarm, untuk layanan latar belakang APK (hemat kuota dan baterai). /ws/talk: bicara langsung.
/ws/listen: dengar langsung (docs/RANCANGAN_HP_ANAK_DAN_SUARA.md bagian 4.2).
"""
from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..audio.listen import RATE, ListenBusy, ListenUnavailable, is_local, ulaw8k
from ..outputs.talk import TalkBusy, TalkUnavailable
from ..outputs.webpush import build_payload, shows_popup
from ..devices import ADMIN
from ..vision.assist import for_phone, settings_for
from .auth import ws_device
from .status import build_status

log = logging.getLogger(__name__)
router = APIRouter()


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    dev = ws_device(ws)
    if dev is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    with ws.app.state.auth.devices.connected(dev, ws, "dashboard", is_local(ws.scope)):
        await _dashboard(ws, ws.app.state.ctx)


async def _dashboard(ws: WebSocket, ctx) -> None:
    q = ctx.bus.subscribe_tagged(["event", "event_update", "dets", "call"])
    try:
        await ws.send_json({"type": "status", "data": build_status(ctx)})
        await ws.send_json({"type": "call", "data": ctx.emergency.view() if ctx.emergency else None})
        next_status = time.monotonic() + 1.0
        while True:
            timeout = max(0.0, next_status - time.monotonic())
            try:
                topic, msg = await asyncio.wait_for(q.get(), timeout=timeout)
                await ws.send_json({"type": topic, "data": msg})
            except asyncio.TimeoutError:
                pass
            if time.monotonic() >= next_status:
                await ws.send_json({"type": "status", "data": build_status(ctx)})
                next_status = time.monotonic() + 1.0
    except (WebSocketDisconnect, RuntimeError):
        pass
    except Exception:
        log.exception("websocket error")
    finally:
        ctx.bus.unsubscribe_tagged(q)


@router.websocket("/ws/alarm")
async def alarm_endpoint(ws: WebSocket, after: int = -1):
    """Alarm yang sama dengan notifikasi HP (severity >= 2), teksnya sudah jadi.

    `after` = `seq` alarm terakhir yang diterima HP: yang terlewat dan belum ditangani dikirim ulang (`missed`).
    Pesan: {"type": "hello", "seq"} (`seq` terakhir di vest), {"type": "alarm", "missed", ...payload}, {"type": "ack", "id"} (id "*" = semua),
    {"type": "call", ...} keadaan panggilan darurat (`phase` idle | ringing | answered | ended), {"type": "recording", "id", "ts",
    "title", "url"} rekaman yang tidak dijawab; HP mengunduhnya dan melewati yang sudah ada, {"type": "yolo", ...} pengaturan
    bantuan YOLO HP ini (vision/assist.py), supaya berlaku juga saat aplikasinya tertutup.
    Sambungan putus diketahui dari ping WebSocket, jadi tidak ada pesan berkala.
    """
    dev = ws_device(ws)
    if dev is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    with ws.app.state.auth.devices.connected(dev, ws, "alarm", is_local(ws.scope)):
        await _alarms(ws, ws.app.state.ctx, after, dev)


async def _alarms(ws: WebSocket, ctx, after: int, dev: dict) -> None:
    q = ctx.bus.subscribe_tagged(["event", "event_update", "call", "recording", "yolo"])  # sebelum membaca DB supaya tidak ada celah
    recv = asyncio.ensure_future(ws.receive())  # hanya untuk tahu klien pergi
    get = None
    sent: set[str] = set()
    try:
        await ws.send_json({"type": "hello", "seq": await ctx.db.last_seq()})
        if dev["id"]:
            await ws.send_json({"type": "yolo", **for_phone(settings_for(dev["id"], dev.get("yolo")))})
        for ev in (await ctx.db.missed_events(after) if after >= 0 else []):
            sent.add(ev["id"])
            await ws.send_json({**build_payload(ev), "event": ev["type"], "type": "alarm", "missed": True})
        if ctx.emergency:
            # selalu dikirim: HP yang sempat terputus tahu sirenenya masih perlu atau tidak
            await ws.send_json({"type": "call", **(ctx.emergency.view() or {"phase": "idle"})})
            for r in await ctx.emergency.missed():
                await ws.send_json({"type": "recording", **r})
        while True:
            get = get or asyncio.ensure_future(q.get())
            await asyncio.wait({get, recv}, return_when=asyncio.FIRST_COMPLETED)
            if recv.done():
                if recv.result().get("type") == "websocket.disconnect":
                    break
                recv = asyncio.ensure_future(ws.receive())
            if get.done():
                (topic, msg), get = get.result(), None
                if topic in ("call", "recording"):
                    await ws.send_json({"type": topic, **msg})
                elif topic == "yolo":
                    if msg["id"] == dev["id"]:
                        await ws.send_json({"type": topic, **for_phone(msg["settings"])})
                elif topic == "event_update":
                    if msg.get("acknowledged"):
                        await ws.send_json({"type": "ack", "id": msg.get("id")})
                elif shows_popup(msg) and msg["id"] not in sent:
                    await ws.send_json({**build_payload(msg), "event": msg["type"], "type": "alarm", "missed": False})
    except (WebSocketDisconnect, RuntimeError):
        pass
    except Exception:
        log.exception("websocket alarm error")
    finally:
        recv.cancel()
        if get:
            get.cancel()
        ctx.bus.unsubscribe_tagged(q)


async def _admin(ws: WebSocket, run) -> None:
    """Bicara dan dengar langsung hanya untuk pengelola; pemantau berbicara lewat panggilan darurat."""
    dev = ws_device(ws)
    if dev is None:
        await ws.close(code=4401)
    elif dev["role"] != ADMIN:
        await ws.close(code=4403, reason="hanya untuk pengelola")
    else:
        await ws.accept()
        with ws.app.state.auth.devices.connected(dev, ws, "suara", is_local(ws.scope)):     # dicabut -> ditutup saat itu juga
            await run(ws)


@router.websocket("/ws/talk")
async def talk_endpoint(ws: WebSocket):
    """Bicara langsung: pesan teks pertama {"rate": 16000}, lalu pesan biner PCM S16LE mono."""
    await _admin(ws, _talk)


async def _talk(ws: WebSocket) -> None:
    talk = ws.app.state.ctx.talk
    started = False
    try:
        hello = await asyncio.wait_for(ws.receive_json(), 5)
        try:
            await talk.start(int(hello.get("rate", 16000)))
            started = True
        except TalkBusy as e:
            await ws.close(code=4409, reason=str(e))
            return
        except (TalkUnavailable, OSError) as e:
            await ws.close(code=4503, reason=str(e)[:120])
            return
        await ws.send_json({"type": "ready"})
        while True:
            try:
                msg = await asyncio.wait_for(ws.receive(), talk.idle_s)
            except asyncio.TimeoutError:
                break
            if msg.get("type") == "websocket.disconnect":
                break
            data = msg.get("bytes")
            if data:
                if not await talk.feed(data):
                    break
            elif msg.get("text") == "stop":
                break
    except (WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
        pass
    except Exception:
        log.exception("websocket talk error")
    finally:
        if started:
            info = await talk.stop()
            try:
                await ws.send_json({"type": "done", **info})
                await ws.close()
            except Exception:
                pass


@router.websocket("/ws/listen")
async def listen_endpoint(ws: WebSocket):
    """Server: {"type":"ready","rate","codec"} lalu potongan biner; {"type":"done","seconds"}. Klien: "stop"."""
    await _admin(ws, _listen)


async def _listen(ws: WebSocket) -> None:
    ctx = ws.app.state.ctx
    listen = ctx.listen
    try:
        if listen is None:
            raise ListenUnavailable("mikrofon tidak tersedia")
        listen.start()
    except ListenBusy as e:
        await ws.close(code=4409, reason=str(e))
        return
    except ListenUnavailable as e:
        await ws.close(code=4503, reason=str(e))
        return
    local = is_local(ws.scope)
    gone = asyncio.ensure_future(_until_stop(ws))
    try:
        await ctx.engine.emit("listen", {"via": "hotspot" if local else "internet"}, force=True)
        await ws.send_json({"type": "ready", "codec": "pcm" if local else "ulaw", "rate": RATE if local else RATE // 2,
                            "max_s": listen.max_s})
        while not gone.done():
            pcm = await listen.read(2 if local else 4)   # 64 / 128 ms per pesan
            if pcm is None:
                break
            await asyncio.wait_for(ws.send_bytes(pcm if local else ulaw8k(pcm)), 10)
    except (WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
        pass
    except Exception:
        log.exception("websocket listen error")
    finally:
        gone.cancel()
        seconds = round(listen.stop())
        try:
            await ws.send_json({"type": "done", "seconds": seconds})
            await ws.close()
        except Exception:
            pass


async def _until_stop(ws: WebSocket) -> None:
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect" or msg.get("text") == "stop":
                return
    except RuntimeError:
        return
