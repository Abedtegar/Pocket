"""Pembuatan aplikasi FastAPI: REST, WebSocket, dan web statis (PWA)."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..devices import Devices
from .assist import router as assist_router
from .auth import Auth
from .band import router as band_router
from .call import router as call_router
from .child import router as child_router
from .devices import router as devices_router
from .routes import public, router
from .ws import router as ws_router


class NoCacheStatic(StaticFiles):
    """Web statis selalu divalidasi ulang (ETag) agar pembaruan UI langsung sampai ke HP/PWA."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        # vendor/: versi ada di nama folder, jadi boleh disimpan HP selamanya
        resp.headers["Cache-Control"] = ("public, max-age=31536000, immutable"
                                         if path.replace("\\", "/").startswith("vendor/") and resp.status_code == 200 else "no-cache")
        return resp


def create_app(ctx) -> FastAPI:
    app = FastAPI(title="Guardian Pocket Device", version=__version__, docs_url="/api/docs",
                  openapi_url="/api/openapi.json", redoc_url=None)
    app.state.ctx = ctx
    app.state.auth = Auth(ctx.cfg.env["WEB_PASSWORD_HASH"], ctx.cfg.env["SESSION_SECRET"],
                          ctx.cfg.path(ctx.cfg.get("storage.db", "data/guardian.db")).parent,
                          ctx.devices or Devices(ctx.db))
    app.include_router(public)
    app.include_router(child_router)
    app.include_router(devices_router)
    app.include_router(band_router)
    app.include_router(assist_router)
    app.include_router(router)
    app.include_router(ws_router)
    app.include_router(call_router)

    web_dir = ctx.cfg.path("web")

    @app.get("/sw.js", include_in_schema=False)
    async def service_worker():
        # dilayani dari root agar scope service worker mencakup seluruh situs
        return FileResponse(web_dir / "sw.js", media_type="application/javascript",
                            headers={"Cache-Control": "no-cache"})

    app.mount("/", NoCacheStatic(directory=web_dir, html=True), name="web")
    return app
