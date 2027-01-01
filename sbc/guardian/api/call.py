"""Suara panggilan darurat (guardian/emergency.py). Pesan biner = µ-law 16 kHz mono, pesan teks = JSON.

/ws/child/call (token HP anak): terima {"type":"state","on","send","answered_by","ended","why"}; `send` = mikrofon perlu menyala,
`answered_by` = penjawab yang masih tersambung, `why` = "ack" (ditandai aman) atau "timeout" (tidak ada yang menjawab).
/ws/call (HP yang masuk): kirim {"do":"answer"}, {"do":"talk","on":true|false} (speaker vest), {"do":"ping"} tiap beberapa detik;
terima {"type":"state", ...}, {"type":"error","text"}, {"type":"ended"}.
"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..audio.listen import is_local
from ..emergency import unlaw
from .auth import ws_device

log = logging.getLogger(__name__)
router = APIRouter()
MAX_FRAME = 16000       # 1 s
GONE_S = 15             # penjawab yang mengirim ping lalu diam selama ini dianggap hilang, supaya HP lain berdering lagi


async def _sender(ws: WebSocket, q: asyncio.Queue) -> None:
    """Dari antrean ke WebSocket, sampai panggilan selesai atau jaringan macet 10 detik."""
    while True:
        item = await q.get()
        if isinstance(item, bytes):
            await asyncio.wait_for(ws.send_bytes(item), 10)
            continue
        await asyncio.wait_for(ws.send_json(item), 10)
        if item.get("ended") or item["type"] == "ended":
            return


async def _run(ws: WebSocket, q: asyncio.Queue, receive) -> None:
    jobs = {asyncio.ensure_future(_sender(ws, q)), asyncio.ensure_future(receive())}
    try:
        done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            e = t.exception()
            if e and not isinstance(e, (WebSocketDisconnect, RuntimeError, asyncio.TimeoutError)):
                log.error("panggilan darurat", exc_info=e)
    finally:
        for t in jobs:
            t.cancel()
        try:
            await ws.close()
        except (RuntimeError, WebSocketDisconnect):     # sudah putus duluan
            pass


@router.websocket("/ws/child/call")
async def child_call(ws: WebSocket, id: str = ""):
    ctx = ws.app.state.ctx
    scheme, _, token = ws.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or ctx.child is None or not ctx.child.valid(token):
        await ws.close(code=4401)
        return
    await ws.accept()
    em = ctx.emergency
    q = await em.phone_joined(id or None)
    if q is None:
        ev = await ctx.db.get_event(id) if id else None
        await ws.send_json({"type": "state", "on": False, "send": False, "answered_by": None, "ended": True,
                            "why": "timeout" if ev and not ev["acknowledged"] else "ack"})
        await ws.close()
        return

    async def receive():
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect" or not ctx.child.valid(token):     # dilepas di tengah panggilan
                return
            if msg.get("bytes"):
                em.phone_audio(msg["bytes"][:MAX_FRAME])
    try:
        await _run(ws, q, receive)
    finally:
        em.phone_left(q)


@router.websocket("/ws/call")
async def parent_call(ws: WebSocket):
    dev = ws_device(ws)
    if dev is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    em = ws.app.state.ctx.emergency
    me = em.join(dev) if em else None
    if me is None:
        await ws.send_json({"type": "ended"})
        await ws.close()
        return
    speaking = False

    async def speak(on: bool) -> None:
        nonlocal speaking
        if on and not speaking:
            error = await em.speak_start(me)
            speaking = error is None
            await ws.send_json({"type": "speaking", "on": speaking} if speaking else {"type": "error", "text": error})
        elif not on and speaking:
            speaking = False
            await em.talk.stop()
            await ws.send_json({"type": "speaking", "on": False})

    async def receive():
        pinged = False
        while True:
            msg = await asyncio.wait_for(ws.receive(), GONE_S if pinged else None)
            if msg["type"] == "websocket.disconnect":
                return
            data = msg.get("bytes")
            if data:
                if speaking:
                    if not await em.talk.feed(unlaw(data[:MAX_FRAME])):
                        await speak(False)
                else:
                    em.to_child(me, data[:MAX_FRAME])
            elif msg.get("text"):
                cmd = json.loads(msg["text"])
                if cmd.get("do") == "answer":
                    em.answer(me)
                elif cmd.get("do") == "talk":
                    await speak(bool(cmd.get("on")))
                elif cmd.get("do") == "ping":
                    pinged = True
    with ws.app.state.auth.devices.connected(dev, ws, "panggilan", is_local(ws.scope)):
        try:
            await _run(ws, me.queue, receive)
        finally:
            try:
                if speaking:
                    await em.talk.stop()
            finally:
                await em.leave(me)
