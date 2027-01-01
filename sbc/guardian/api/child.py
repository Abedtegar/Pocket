"""Endpoint HP anak, dan cookie orang tua tidak dipakai di sini. Di luar ini token HP anak hanya membuka /ws/child/call,
/ws/assist, dan /api/model."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..devices import CHILD
from ..vision.assist import for_phone, settings_for
from .auth import require_auth

router = APIRouter(prefix="/api/child")


class PairBody(BaseModel):
    password: str = Field(max_length=200)      # password dashboard atau kode undangan HP anak
    name: str = Field("HP anak", max_length=80)
    phone: str = Field("", max_length=30)      # nomor orang tua untuk tombol telepon di HP anak


class PasswordBody(BaseModel):
    password: str = Field(max_length=200)


class Location(BaseModel):
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    acc_m: float | None = Field(None, ge=0, le=100000)
    age_s: float = Field(0, ge=0)
    code: str | None = Field(None, max_length=32)
    battery: int | None = Field(None, ge=0, le=100)


def child_token(request: Request):
    """Dependency: token HP anak yang masih berlaku -> AppContext."""
    ctx = request.app.state.ctx
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not ctx.child.valid(token):
        raise HTTPException(401, "HP anak belum dipasangkan atau sudah dilepas")
    return ctx


async def _check_password(request: Request, password: str, roles: tuple[str, ...] = ()) -> None:
    if await request.app.state.auth.sign_in(request, password, roles) is None:
        raise HTTPException(403, "password salah")


def _view(ctx, near: bool | None = None) -> dict:
    child = ctx.state.get("child")
    return {"near": child["near"] if near is None else near, "near_via": child["near_via"], "beacon": child["beacon"] == "ok",
            "src": ctx.state.value("gps", "src"), "move_s": float(ctx.cfg.get("child.move_s", 10)),
            "idle_s": float(ctx.cfg.get("child.idle_s", 20)),
            "yolo": for_phone(settings_for(CHILD, ctx.child.yolo)),
            "phone": re.sub(r"[^\d+]", "", str(ctx.cfg.get("child.parent_phone") or ""))[:20]}


@router.post("/pair")
async def pair(body: PairBody, request: Request):
    ctx = request.app.state.ctx
    clean, bad = ctx.cfg.check_overrides({"child": {"parent_phone": body.phone}})
    if bad:
        raise HTTPException(400, "nomor telepon orang tua tidak benar")     # sebelum kode undangan terpakai
    await _check_password(request, body.password, (CHILD,))
    if body.phone.strip():
        await ctx.save_overrides(clean)
    return {"token": await ctx.child.pair(body.name.strip() or "HP anak"), "phone": _view(ctx)["phone"]}


@router.get("/status")
async def status(ctx=Depends(child_token)):
    return _view(ctx)


@router.post("/location")
async def location(body: Location, request: Request, ctx=Depends(child_token)):
    near = ctx.child.report(local=bool(request.scope.get("guideo_local")), **body.model_dump())
    return _view(ctx, near)


@router.post("/panic")
async def panic(body: Location, request: Request, ctx=Depends(child_token)):
    """Tombol darurat: berlaku juga saat jauh dari vest, dan lokasinya lokasi HP."""
    near = ctx.child.report(local=bool(request.scope.get("guideo_local")), **body.model_dump())
    data, loc = {"source": "phone", "near": near}, None
    if body.lat is not None and body.lon is not None:
        loc = {"lat": round(body.lat, 6), "lon": round(body.lon, 6), "loc_src": "phone", "loc_age_s": int(body.age_s)}
        if body.acc_m is not None:
            data["acc_m"] = round(body.acc_m)
    return {"ok": True, "id": await ctx.emergency.press(ctx.engine, data, loc)}   # suaranya lewat /ws/child/call


@router.post("/panic/off")
async def panic_off(ctx=Depends(child_token)):
    """Tombol dimatikan di HP anak. Alarm orang tua tetap sampai ditandai aman."""
    ctx.emergency.release("phone")
    return {"ok": True}


@router.post("/unpair")
async def unpair(body: PasswordBody, request: Request, ctx=Depends(child_token)):
    """Dari HP anak: kembali menjadi HP orang tua, butuh password dashboard."""
    await _check_password(request, body.password)
    await ctx.child.unpair()
    return {"ok": True}


@router.delete("", dependencies=[Depends(require_auth)])
async def remove(request: Request):
    """Dari dashboard orang tua."""
    await request.app.state.ctx.child.unpair()
    return {"ok": True}


