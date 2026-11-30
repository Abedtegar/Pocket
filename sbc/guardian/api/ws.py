"""WebSocket /ws: push `status` (1 Hz), `event` / `event_update` dan `dets` (kotak deteksi, real-time)."""
from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..outputs.talk import TalkBusy, TalkUnavailable
from .auth import ws_authorized
from .status import build_status

log = logging.getLogger(__name__)
router = APIRouter()


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    if not ws_authorized(ws):
        await ws.close(code=4401)
        return
    await ws.accept()
    ctx = ws.app.state.ctx
    q = ctx.bus.subscribe_tagged(["event", "event_update", "dets"])
    try:
        await ws.send_json({"type": "status", "data": build_status(ctx)})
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


@router.websocket("/ws/talk")
async def talk_endpoint(ws: WebSocket):
    """Bicara langsung: pesan teks pertama {"rate": 16000}, lalu pesan biner PCM S16LE mono."""
    if not ws_authorized(ws):
        await ws.close(code=4401)
        return
    await ws.accept()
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
