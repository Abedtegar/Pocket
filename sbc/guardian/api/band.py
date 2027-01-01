"""Pairing band dari aplikasi (menu Perangkat). Vest yang mencari dan memasangkan; HP hanya menyuruh."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..sensors.band import PairError
from .auth import require_auth

router = APIRouter(prefix="/api/band", dependencies=[Depends(require_auth)])


class PairBody(BaseModel):
    address: str = Field(pattern=r"^([0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}|tcp:127\.0\.0\.1:\d{1,5})$")    # tcp = simulator


def band(request: Request):
    if request.app.state.ctx.band is None:
        raise HTTPException(503, "band dinonaktifkan di config.yaml vest (band.enabled)")
    return request.app.state.ctx.band


async def _try(work):
    try:
        return await work
    except PairError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/search")
async def search(b=Depends(band)):
    return {"bands": await _try(b.search())}


@router.post("/pair")
async def pair(body: PairBody, b=Depends(band)):
    return await _try(b.pair(body.address))


@router.delete("")
async def release(b=Depends(band)):
    await _try(b.release())
    return {"ok": True}
