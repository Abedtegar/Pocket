"""Pembuatan aplikasi FastAPI: REST, WebSocket, dan web statis (PWA)."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..devices import Devices
from .assist import router as assist_router
from .auth import COOKIE, Auth
from .band import router as band_router
from .call import router as call_router
from .child import router as child_router
from .devices import router as devices_router
from .guard import ANON_BYTES, USER_BYTES, BodyLimit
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

    def body_limit(scope) -> int:
        if app.state.auth.device(Request(scope).cookies.get(COOKIE)) is None:
            return ANON_BYTES
        upload = scope["path"] == "/api/sounds"
        return int((float(ctx.cfg.get("automation.max_sound_mb", 10)) + 1) * 1024 * 1024) if upload else USER_BYTES
    app.add_middleware(BodyLimit, limit=body_limit)

    @app.exception_handler(RequestValidationError)
    async def invalid(_request, e):
        # bawaan FastAPI memantulkan seluruh isi kiriman
        return JSONResponse({"detail": [{"loc": x["loc"], "msg": x["msg"]} for x in e.errors()]}, 422)

    web_dir = ctx.cfg.path("web")

    @app.get("/sw.js", include_in_schema=False)
    async def service_worker():
        # dilayani dari root agar scope service worker mencakup seluruh situs
        return FileResponse(web_dir / "sw.js", media_type="application/javascript",
                            headers={"Cache-Control": "no-cache"})

    app.mount("/", NoCacheStatic(directory=web_dir, html=True), name="web")
    return app
