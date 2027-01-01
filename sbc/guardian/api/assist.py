"""HP membantu YOLO (vision/assist.py). Hanya lewat hotspot dan hanya HP pengelola, karena hasilnya ikut menentukan alarm.

/ws/assist: vest mengirim {"type":"hello","model","size","conf","iou"}; HP memuat model (GET /api/model bila belum punya) lalu
mengirim {"ready": hash}. Vest mengirim frame (biner: nomor urut uint32 little-endian + JPEG), HP menjawab {"seq","w","h","ms",
"dets":[[kelas, conf, x1, y1, x2, y2], ...]}. {"bye": sebab} = HP berhenti membantu. 4409 = HP lain sedang membantu, 4503 = tidak bisa.
"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from ..audio.listen import is_local
from ..devices import ADMIN
from .auth import require_auth, ws_device

log = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/model", dependencies=[Depends(require_auth)])
async def model(request: Request):
    a = request.app.state.ctx.assist
    if a is None or a.model is None:
        raise HTTPException(404, "model tidak tersedia untuk HP")
    return FileResponse(a.model["path"], media_type="application/octet-stream", headers={"X-Model-Hash": a.model["hash"]})


@router.websocket("/ws/assist")
async def ws_assist(ws: WebSocket):
    ctx, dev = ws.app.state.ctx, ws_device(ws)
    if dev is None or dev["role"] != ADMIN:
        await ws.close(code=4401 if dev is None else 4403)
        return
    await ws.accept()
    a = ctx.assist
    why = "tidak didukung vest ini" if a is None else "hanya lewat hotspot" if not is_local(ws.scope) else a.unusable()
    if why:
        await ws.close(code=4503, reason=why)
        return
    cfg = ctx.cfg
    conf = float(cfg.get("vision.conf", 0.45))
    wake = float(cfg.get("vision.adaptive.wake_conf", 0.25)) if cfg.get("vision.adaptive.enabled", False) else conf
    await ws.send_json({"type": "hello", "model": a.model["hash"], "size": a.model["size"], "conf": min(conf, wake),
                        "iou": float(cfg.get("vision.iou", 0.45))})
    sender, attached, reason = None, False, "HP terputus"

    async def send_frames():
        last = -1
        while True:
            period = 1 / max(0.2, float(cfg.get("vision.assist.fps", 3)))
            jpeg, _, seq = ctx.reader.latest()
            paused = ctx.pipeline is not None and ctx.pipeline.paused
            frame = a.next_frame(jpeg) if seq != last and not paused else None
            if frame is None:
                await asyncio.sleep(0.03)
                continue
            last = seq
            await asyncio.wait_for(ws.send_bytes(frame[0].to_bytes(4, "little") + frame[1]), 5)
            await asyncio.sleep(period)
    try:
        with ws.app.state.auth.devices.connected(dev, ws, "yolo", True):    # dicabut atau diturunkan -> sambungan ini ditutup
            while True:
                msg = json.loads(await ws.receive_text())
                if "bye" in msg:
                    reason = str(msg["bye"])[:80]
                    break
                if "ready" in msg:
                    if msg["ready"] != a.model["hash"] or not (attached or a.attach(dev["name"])):
                        await ws.close(code=4409, reason="HP lain sedang membantu")
                        return
                    attached = True
                    sender = sender or asyncio.ensure_future(send_frames())
                elif attached:
                    a.result(msg)
        await ws.close()
    except WebSocketDisconnect:
        pass
    except (ValueError, KeyError, TypeError) as e:
        log.warning("hasil deteksi dari HP ditolak: %s", e)
        reason = "jawaban HP tidak benar"
        await ws.close(code=4400)
    finally:
        if sender:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
        if attached:
            a.detach(reason)
