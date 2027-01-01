"""HP membantu YOLO (vision/assist.py). Hanya lewat hotspot; semua HP yang memakai APK boleh, termasuk HP anak (token, bukan cookie).

/ws/assist: vest mengirim {"type":"hello","model","size","conf","iou","phone":{pengaturan HP ini}}, dan lagi setiap pengaturannya
diubah; HP memuat model (GET /api/model bila belum punya) lalu mengirim {"ready": hash}. Vest mengirim frame (biner: nomor urut
uint32 little-endian + JPEG) hanya ke HP yang sedang dipakai, HP menjawab {"seq","w","h","ms","dets":[[kelas, conf, x1, y1, x2, y2],
...]}. {"bye": sebab} = HP berhenti membantu. 4401 = belum masuk, 4503 = tidak bisa.
/api/assist: pengaturan tiap HP dan HP pilihan (menu Perangkat).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..audio.listen import is_local
from ..devices import CHILD
from ..vision.assist import OFF, PREFER_KEY, SPEEDS, for_phone, settings_for
from .auth import require_auth, ws_device
from .child import child_token

log = logging.getLogger(__name__)
router = APIRouter()


# ---------------- pengaturan ----------------
class PreferBody(BaseModel):
    prefer: str | None


class SettingsBody(BaseModel):
    on: bool | None = None
    speed: Literal["hemat", "seimbang", "cepat"] | None = None
    when: Literal["open", "always", "charging"] | None = None
    battery: int | None = Field(None, ge=20, le=80)
    heat: int | None = Field(None, ge=35, le=45)


def _phones(app) -> dict[str, dict]:
    """id -> {name, settings} semua HP yang bisa membantu."""
    ctx, out = app.state.ctx, {}
    if ctx.child is not None and ctx.child.paired:
        out[CHILD] = {"name": ctx.state.value("child", "name") or "HP anak", "settings": settings_for(CHILD, ctx.child.yolo)}
    for d in app.state.auth.devices.apps():
        out[d["id"]] = {"name": d["name"], "settings": settings_for(d["id"], d.get("yolo"))}
    return out


@router.get("/api/assist", dependencies=[Depends(require_auth)])
async def assist(request: Request):
    a, phones = request.app.state.ctx.assist, _phones(request.app)
    if a is None:
        raise HTTPException(404, "tidak didukung vest ini")
    return {"problem": a.unusable(), "prefer": a.prefer if a.prefer in phones else None,
            "phones": [{"id": i, "child": i == CHILD, **p, "state": a.state_of(i), "note": a.notes.get(i, "")} for i, p in phones.items()]}


@router.put("/api/assist", dependencies=[Depends(require_auth)])
async def prefer(body: PreferBody, request: Request):
    ctx = request.app.state.ctx
    if body.prefer is not None and body.prefer not in _phones(request.app):
        raise HTTPException(404, "HP tidak ada")
    await ctx.db.set_setting(PREFER_KEY, body.prefer)
    ctx.assist.prefer = body.prefer
    return {"ok": True}


@router.put("/api/assist/{phone_id}", dependencies=[Depends(require_auth)])
async def settings(phone_id: str, body: SettingsBody, request: Request):
    ctx, phone = request.app.state.ctx, _phones(request.app).get(phone_id)
    if phone is None:
        raise HTTPException(404, "HP tidak ada")
    new = {**phone["settings"], **body.model_dump(exclude_none=True)}
    await (ctx.child.set_yolo(new) if phone_id == CHILD else request.app.state.auth.devices.set_yolo(phone_id, new))
    ctx.assist.unblock(phone_id)
    ctx.bus.publish("yolo", {"id": phone_id, "settings": new})      # HP yang aplikasinya tertutup mendengarnya lewat /ws/alarm
    return new


# ---------------- untuk HP ----------------
def _phone_or_child(request: Request) -> None:
    (child_token if "authorization" in request.headers else require_auth)(request)


@router.get("/api/model", dependencies=[Depends(_phone_or_child)])
async def model(request: Request):
    a = request.app.state.ctx.assist
    if a is None or a.model is None:
        raise HTTPException(404, "model tidak tersedia untuk HP")
    return FileResponse(a.model["path"], media_type="application/octet-stream", headers={"X-Model-Hash": a.model["hash"]})


@router.websocket("/ws/assist")
async def ws_assist(ws: WebSocket):
    ctx, auth = ws.app.state.ctx, ws.app.state.auth
    token = ws.headers.get("authorization", "").removeprefix("Bearer ")
    if token:
        dev = {"id": CHILD, "name": ctx.state.value("child", "name")} if ctx.child and ctx.child.valid(token) else None
    else:
        dev = ws_device(ws)
    if dev is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    a = ctx.assist
    why = "tidak didukung vest ini" if a is None else "hanya lewat hotspot" if not is_local(ws.scope) else a.unusable()
    if why:
        await ws.close(code=4503, reason=why)
        return
    id_ = dev["id"] or "tanpa-login"
    cfg = ctx.cfg
    conf = float(cfg.get("vision.conf", 0.45))
    wake = float(cfg.get("vision.adaptive.wake_conf", 0.25)) if cfg.get("vision.adaptive.enabled", False) else conf
    hello = {"type": "hello", "model": a.model["hash"], "size": a.model["size"], "conf": min(conf, wake),
             "iou": float(cfg.get("vision.iou", 0.45))}
    ready, reason = False, "HP terputus"

    async def send():
        told, attached, last = None, False, -1
        while True:
            if token and not ctx.child.valid(token):
                await ws.close(code=4401)
                return
            s = settings_for(id_, ctx.child.yolo if token else dev.get("yolo"))
            if s != told:
                told = s
                await ws.send_json({**hello, "phone": for_phone(s)})
            if (ready and s["on"]) != attached:
                attached = not attached
                if attached:
                    a.attach(ws, id_, dev["name"])
                else:
                    a.detach(ws, "dimatikan di pengaturan")
            jpeg, _, seq = ctx.reader.latest()
            paused = ctx.pipeline is not None and ctx.pipeline.paused
            frame = a.next_frame(ws, jpeg) if attached and seq != last and not paused else None
            if frame is None:
                await asyncio.sleep(0.03 if a.current is ws else 0.2)
                continue
            last = seq
            await asyncio.wait_for(ws.send_bytes(frame[0].to_bytes(4, "little") + frame[1]), 5)
            await asyncio.sleep(1 / SPEEDS[s["speed"]][0])

    async def receive():
        nonlocal ready, reason
        while True:
            msg = json.loads(await ws.receive_text())
            if "bye" in msg:
                reason = str(msg["bye"])[:80]
                return
            if "ready" in msg:
                ready = msg["ready"] == a.model["hash"]
            else:
                a.result(msg)

    with auth.devices.connected({"id": None} if token else dev, ws, "yolo", True):    # dicabut atau ganti peran -> sambungan ditutup
        jobs = {asyncio.ensure_future(send()), asyncio.ensure_future(receive())}
        code = 1000
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                e = t.exception()
                if isinstance(e, (ValueError, KeyError, TypeError)):
                    log.warning("hasil deteksi dari HP ditolak: %s", e)
                    code, reason = 4400, "jawaban HP tidak benar"
                elif e and not isinstance(e, (WebSocketDisconnect, RuntimeError, asyncio.TimeoutError)):
                    log.error("bantuan YOLO", exc_info=e)
        finally:
            for t in jobs:
                t.cancel()
            a.detach(ws, reason)                # sebelum menunggu apa pun: HP yang hilang tidak boleh tetap dianggap membantu
            await asyncio.wait(jobs)            # bukan gather: pembatalan dari luar harus sampai utuh
            if a.state_of(id_) == OFF:                  # juga bila HP pamit sebelum sempat dipakai; bukan bila sudah menyambung lagi
                a.notes[id_] = reason
            try:
                await ws.close(code=code)
            except (RuntimeError, WebSocketDisconnect):  # sudah putus duluan
                pass
