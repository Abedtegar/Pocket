"""Menu Perangkat: daftar HP yang memantau, undangan, peran, dan pencabutan. Perangkat vest sendiri ada di /api/status."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .auth import require_auth

router = APIRouter(prefix="/api/devices", dependencies=[Depends(require_auth)])
OLD_PUSH = "old"      # langganan notifikasi browser dari sebelum login per HP


class InviteBody(BaseModel):
    role: Literal["admin", "monitor", "child"] = "monitor"


class DeviceBody(BaseModel):
    name: str | None = Field(None, max_length=60)
    role: Literal["admin", "monitor"] | None = None


@router.get("")
async def devices(request: Request):
    me = request.state.device
    return {"me": me, "phones": request.app.state.auth.devices.view(me["id"]),
            "old_push": await request.app.state.ctx.db.push_sub_count_old()}


@router.post("/invite")
async def invite(body: InviteBody, request: Request):
    if not request.app.state.auth.enabled:
        raise HTTPException(400, "password dashboard belum diatur di vest, jadi siapa pun bisa masuk tanpa kode")
    return request.app.state.auth.devices.invite(body.role)


@router.patch("/{device_id}")
async def update(device_id: str, body: DeviceBody, request: Request):
    d = request.app.state.auth.devices
    if d.get(device_id) is None:
        raise HTTPException(404, "perangkat tidak ada")
    if device_id == request.state.device["id"] and body.role:
        raise HTTPException(400, "peran HP ini hanya bisa diganti dari HP pengelola lain")
    await d.update(device_id, body.name, body.role)
    return {"ok": True}


@router.delete("/{device_id}")
async def remove(device_id: str, request: Request):
    if device_id == OLD_PUSH:
        await request.app.state.ctx.db.push_sub_delete_device(None)
    elif not await request.app.state.auth.devices.remove(device_id):
        raise HTTPException(404, "perangkat tidak ada")
    return {"ok": True}
