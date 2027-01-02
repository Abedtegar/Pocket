"""Endpoint REST (plan.md 8.1) + endpoint uji dan rekam dataset."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from ..automation import blocks as automation_blocks
from ..engine.event_engine import SEVERITY
from ..fight.monitor import MODE_KEY, MODES
from ..outputs.sound_library import SoundError
from ..devices import ADMIN, MONITOR, guess_name
from .auth import COOKIE, MAX_AGE, require_auth
from .status import build_status

log = logging.getLogger(__name__)

public = APIRouter()
router = APIRouter(dependencies=[Depends(require_auth)])


def ctx_of(request: Request):
    return request.app.state.ctx


# ---------------- auth ----------------
class LoginBody(BaseModel):
    password: str = Field(max_length=200)      # password dashboard atau kode undangan
    name: str = Field("", max_length=60)


@public.post("/api/login")
async def login(body: LoginBody, request: Request, response: Response):
    auth = request.app.state.auth
    role = await auth.sign_in(request, body.password, (ADMIN, MONITOR))
    if role is None:
        raise HTTPException(401, "password salah")
    if not auth.enabled:
        return {"ok": True}
    old = auth.device(request.cookies.get(COOKIE))  # masuk lagi di HP yang sama: jangan tercatat dua kali
    if old:
        await auth.devices.remove(old["id"])
    ua = request.headers.get("user-agent", "")
    dev = await auth.devices.add(body.name or guess_name(ua), role, "aplikasi" if "GUIDEO-APK" in ua else "browser")
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(COOKIE, auth.make_token(dev["id"]), max_age=MAX_AGE, httponly=True, samesite="lax", secure=secure)
    return {"ok": True}


@public.post("/api/logout")
async def logout(request: Request, response: Response):
    dev = request.app.state.auth.device(request.cookies.get(COOKIE))
    if dev and dev["id"]:
        await request.app.state.auth.devices.remove(dev["id"])
    response.delete_cookie(COOKIE)
    return {"ok": True}


@public.get("/api/auth")
async def auth_info(request: Request):
    auth = request.app.state.auth
    token = request.cookies.get(COOKIE)
    dev = auth.device(token)
    return {"auth_required": auth.enabled, "logged_in": dev is not None, "revoked": auth.revoked(token),
            "device": dev and {k: dev[k] for k in ("id", "name", "role")}}


# ---------------- status & riwayat ----------------
@router.get("/api/status")
async def status(request: Request):
    return build_status(ctx_of(request))


@router.get("/api/debug/sensors")
async def debug_sensors(request: Request):
    """Data mentah semua sensor (diagnostik wiring). age_s = detik sejak data terakhir."""
    ctx = ctx_of(request)
    now = time.time()
    raw = ctx.state.get("raw")
    for v in raw.values():
        if isinstance(v, dict) and v.get("ts"):
            v["age_s"] = round(now - v.pop("ts"), 1)
    st = ctx.state.snapshot()
    return {"raw": dict(sorted(raw.items())), "stream": st["stream"], "power": st["power"], "gps": st["gps"],
            "hr": st["hr"], "camera": st["camera"], "band": st["band"], "net": st["net"], "panic": st["panic"],
            "mic": st["mic"], "beacon": st["child"]["beacon"], "speaker": _speaker_diag(ctx, now)}


def _speaker_diag(ctx, now: float) -> dict:
    sp = ctx.speaker
    if sp is None:
        return {}
    last = dict(sp.last)
    if last.get("ts"):
        last["age_s"] = round(now - last.pop("ts"), 1)
    return {"enabled": sp.enabled, "device": sp.device, "card": sp.card, "present": sp.device_present(),
            "volume_pct": sp.volume_pct, "last": last,
            "automation": ctx.automation.status() if ctx.automation else None}


@router.get("/api/power")
async def power(request: Request, minutes: float = Query(60, gt=0, le=60 * 24 * 7)):
    return await ctx_of(request).db.power_since(minutes)


@router.get("/api/hr")
async def hr(request: Request, minutes: float = Query(60, gt=0, le=60 * 24 * 7)):
    return await ctx_of(request).db.hr_since(minutes)


@router.get("/api/track")
async def track(request: Request, minutes: float = Query(60, gt=0, le=60 * 24 * 7)):
    return await ctx_of(request).db.track_since(minutes)


@router.get("/api/events")
async def events(request: Request, limit: int = Query(100, gt=0, le=1000), type: str | None = None,
                 offset: int = Query(0, ge=0)):
    return await ctx_of(request).db.list_events(limit, type or None, offset)


@router.post("/api/events/ack_all")
async def ack_all(request: Request):
    ctx = ctx_of(request)
    call = ctx.emergency.call if ctx.emergency else None
    return {"acknowledged": await ctx.engine.ack_all(call and call.id), "call_kept": call is not None}


@router.post("/api/events/{ev_id}/ack")
async def ack(ev_id: str, request: Request):
    if not await ctx_of(request).engine.ack(ev_id):
        raise HTTPException(404, "event tidak ditemukan")
    return {"ok": True}


# ---------------- zona ----------------
class ZoneBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    radius_m: float = Field(gt=0, le=50000)
    active: bool = True


class ZonePatch(BaseModel):
    name: str | None = None
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    radius_m: float | None = Field(None, gt=0, le=50000)
    active: bool | None = None


@router.get("/api/zones")
async def zones(request: Request):
    return await ctx_of(request).db.list_zones()


@router.post("/api/zones")
async def add_zone(body: ZoneBody, request: Request):
    ctx = ctx_of(request)
    zid = await ctx.db.add_zone(body.name, body.lat, body.lon, body.radius_m, body.active)
    await ctx.rules.reload_zones()
    return {"id": zid}


@router.put("/api/zones/{zone_id}")
async def update_zone(zone_id: int, body: ZonePatch, request: Request):
    ctx = ctx_of(request)
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if not await ctx.db.update_zone(zone_id, fields):
        raise HTTPException(404, "zona tidak ditemukan")
    await ctx.rules.reload_zones()
    return {"ok": True}


@router.delete("/api/zones/{zone_id}")
async def delete_zone(zone_id: int, request: Request):
    ctx = ctx_of(request)
    if not await ctx.db.delete_zone(zone_id):
        raise HTTPException(404, "zona tidak ditemukan")
    await ctx.rules.reload_zones()
    return {"ok": True}


# ---------------- pengaturan ----------------
@router.get("/api/settings")
async def get_settings(request: Request):
    return ctx_of(request).cfg.editable_view()


@router.put("/api/settings")
async def put_settings(request: Request, body: dict = Body(...)):
    ctx = ctx_of(request)
    clean, bad = ctx.cfg.check_overrides(body)
    if bad:         # semua atau tidak sama sekali: "tersimpan" tidak boleh menutupi kolom yang dibuang
        raise HTTPException(400, {"error": "ditolak", "fields": bad})
    if not clean:
        raise HTTPException(400, "tidak ada pengaturan valid")
    await ctx.save_overrides(clean)
    if "speaker" in clean and ctx.speaker is not None and ctx.cfg.get("speaker.volume_pct") is not None:
        await asyncio.to_thread(ctx.speaker.set_volume, int(ctx.cfg.get("speaker.volume_pct")))
    if "mic" in clean and ctx.mic is not None:
        ctx.mic.apply()
    return ctx.cfg.editable_view()


# ---------------- video ----------------
# view "raw": JPEG langsung dari UsbCamera (tidak menunggu inferensi -> delay minimal);
# view "processed": hasil preprocess + anotasi dari pipeline vision (ikut fps vision).
# fps preview turun bertahap ke api.stream_hot_fps mengikuti level panas rem termal vision.
def _max_fps(ctx) -> float:
    full = float(ctx.cfg.get("api.stream_max_fps", 15))
    if ctx.camera is not None:
        full = min(full, ctx.camera.sensor.get("fps", full))
    hot = min(full, float(ctx.cfg.get("api.stream_hot_fps", 8)))
    return max(0.5, round(full - (full - hot) * ctx.state.value("vision", "thermal_level", 0.0), 1))


def _frame_now(ctx, view: str) -> tuple[bytes | None, int]:
    if view == "raw":
        jpeg, _, seq = ctx.reader.latest()
        return jpeg, seq
    return ctx.pipeline.latest(view)  # sekaligus menandai ada penonton -> pipeline meng-encode


async def _next_frame(ctx, view: str, last_seq: int, timeout: float) -> tuple[bytes | None, int]:
    """Frame dengan seq != last_seq, menunggu maks `timeout` detik. Raw dibangunkan callback reader."""
    jpeg, seq = _frame_now(ctx, view)
    if jpeg and seq != last_seq:
        return jpeg, seq
    loop = asyncio.get_running_loop()
    ev = asyncio.Event()
    cb = None
    if view == "raw":
        def cb(_jpeg, _ts):
            loop.call_soon_threadsafe(ev.set)
        ctx.reader.add_frame_callback(cb)
    try:
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            ev.clear()
            try:
                await asyncio.wait_for(ev.wait(), timeout=0.05 if cb is None else deadline - loop.time())
            except asyncio.TimeoutError:
                pass
            jpeg, seq = _frame_now(ctx, view)
            if jpeg and seq != last_seq:
                return jpeg, seq
        return jpeg, seq
    finally:
        if cb is not None:
            ctx.reader.remove_frame_callback(cb)


@router.get("/api/frame")
async def frame(request: Request, view: str = Query("raw", pattern="^(raw|processed)$"),
                after: int = Query(-1)):
    """Satu frame terbaru yang lebih baru dari `after` (pull: klien minta frame berikutnya setelah yang ini
    tampil, jadi tidak ada antrean frame di jaringan -> delay tidak menumpuk walau koneksi lambat)."""
    ctx = ctx_of(request)
    jpeg, seq = await _next_frame(ctx, view, after, timeout=2.0)
    headers = {"Cache-Control": "no-store", "X-Seq": str(seq), "X-Max-Fps": str(_max_fps(ctx))}
    if not jpeg:
        raise HTTPException(503, "belum ada frame")
    if seq == after:
        return Response(status_code=204, headers=headers)
    return Response(jpeg, media_type="image/jpeg", headers=headers)


@router.get("/api/stream")
async def stream(request: Request, view: str = Query("processed", pattern="^(raw|processed)$")):
    """MJPEG (kompatibilitas/klien lain). Web memakai /api/frame."""
    ctx = ctx_of(request)
    interval = 1.0 / _max_fps(ctx)

    async def gen():
        last = -1
        loop = asyncio.get_running_loop()
        auth, token = request.app.state.auth, request.cookies.get(COOKIE)
        while not await request.is_disconnected() and auth.device(token):       # dicabut: berhenti saat itu juga
            t0 = loop.time()
            jpeg, seq = await _next_frame(ctx, view, last, timeout=1.0)
            if jpeg and seq != last:
                last = seq
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
            rest = interval - (loop.time() - t0)
            if rest > 0:
                await asyncio.sleep(rest)

    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


@router.get("/api/camera/snapshot")
async def camera_snapshot(request: Request, view: str = Query("processed", pattern="^(raw|processed)$")):
    ctx = ctx_of(request)
    _, seq = _frame_now(ctx, view)  # processed: frame lama mungkin belum ter-encode; tunggu frame baru
    jpeg, _ = await _next_frame(ctx, view, seq, timeout=2.0)
    if not jpeg:
        raise HTTPException(503, "belum ada frame")
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# ---------------- kamera ----------------
@router.get("/api/camera/sensor")
async def get_sensor(request: Request):
    ctx = ctx_of(request)
    return {"sensor": ctx.camera.get_sensor(), "esp_state": ctx.state.value("camera", "esp_state")}


@router.put("/api/camera/sensor")
async def put_sensor(request: Request, body: dict = Body(...)):
    res = await ctx_of(request).camera.set_sensor(body)
    if res["errors"] and not res["applied"]:
        raise HTTPException(400, res["errors"])
    return res


@router.get("/api/camera/preprocess")
async def get_preprocess(request: Request):
    return ctx_of(request).camera.get_preprocess()


@router.put("/api/camera/preprocess")
async def put_preprocess(request: Request, body: dict = Body(...)):
    try:
        return await ctx_of(request).camera.set_preprocess(body)
    except (TypeError, ValueError) as e:
        raise HTTPException(400, str(e))


class PresetBody(BaseModel):
    name: str = Field(min_length=1, max_length=40)


@router.get("/api/camera/presets")
async def presets(request: Request):
    return await ctx_of(request).camera.list_presets()


@router.post("/api/camera/presets")
async def save_preset(body: PresetBody, request: Request):
    try:
        return await ctx_of(request).camera.save_preset(body.name)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/camera/presets/{name}")
async def delete_preset(name: str, request: Request):
    try:
        if not await ctx_of(request).camera.delete_preset(name):
            raise HTTPException(404, "preset tidak ditemukan")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/api/camera/presets/{name}/apply")
async def apply_preset(name: str, request: Request):
    try:
        return await ctx_of(request).camera.apply_preset(name)
    except KeyError:
        raise HTTPException(404, "preset tidak ditemukan")


@router.post("/api/camera/reset")
async def reset_camera(request: Request):
    return await ctx_of(request).camera.reset_default()


# ---------------- snapshot file ----------------
@router.get("/snapshots/{path:path}")
async def snapshot_file(path: str, request: Request):
    p = ctx_of(request).snapshots.resolve(path)
    if p is None:
        raise HTTPException(404, "snapshot tidak ditemukan")
    return FileResponse(p, media_type="image/jpeg")


@router.get("/audio/{path:path}")
async def audio_file(path: str, request: Request):
    p = ctx_of(request).audio.resolve(path)
    if p is None:
        raise HTTPException(404, "rekaman tidak ditemukan (dihapus setelah beberapa hari)")
    return FileResponse(p, media_type="audio/ogg")


@router.get("/clips/{path:path}")
async def clip_file(path: str, request: Request):
    p = ctx_of(request).clips.resolve(path)
    if p is None:
        raise HTTPException(404, "klip tidak ditemukan (dihapus setelah beberapa hari)")
    return FileResponse(p, media_type="video/mp4")


# ---------------- deteksi perkelahian ----------------
class FightBody(BaseModel):
    mode: Literal["mati", "vest", "hp", "gabungan"]


@router.get("/api/fight")
async def fight(request: Request):
    f = ctx_of(request).fight
    if f is None:
        raise HTTPException(404, "tidak didukung vest ini")
    return f.view()


@router.put("/api/fight")
async def set_fight(body: FightBody, request: Request):
    ctx = ctx_of(request)
    if ctx.fight is None:
        raise HTTPException(404, "tidak didukung vest ini")
    if why := MODES[body.mode]:
        raise HTTPException(409, why)
    await ctx.db.set_setting(MODE_KEY, body.mode)
    ctx.fight.set_mode(body.mode)
    return ctx.fight.view()


# ---------------- uji ----------------
@router.post("/api/test/speaker")
async def test_speaker(request: Request, body: dict = Body(default={})):
    ctx = ctx_of(request)
    sound = body.get("sound") or "test.wav"
    if not ctx.sounds.exists(sound):
        raise HTTPException(400, "suara tidak dikenal")
    res = await asyncio.to_thread(ctx.speaker.self_test, sound)
    if not res.get("ok"):
        raise HTTPException(503, res.get("error") or "speaker gagal")
    return res


@router.post("/api/net/speedtest")
async def net_speedtest(request: Request):
    """Uji kecepatan internet; memakai kuota modem (±4 MB)."""
    st = ctx_of(request).speedtest
    if st is None:
        raise HTTPException(503, "uji kecepatan belum siap")
    if st.running:
        raise HTTPException(409, "uji kecepatan sedang berjalan")
    try:
        return await st.run()
    except Exception:
        raise HTTPException(503, "uji kecepatan gagal")     # bukan 502: di HP itu berarti vest tidak terjangkau


@router.post("/api/test/telegram")
async def test_telegram(request: Request):
    ctx = ctx_of(request)
    if not ctx.telegram.enabled:
        raise HTTPException(400, "Telegram belum dikonfigurasi (.env)")
    try:
        await ctx.telegram.send_text(f"✅ [UJI] Pesan uji Guardian\nWaktu: {ctx.cfg.now():%d-%m-%Y %H:%M:%S}")
    except Exception as e:
        raise HTTPException(503, f"gagal: {e}")
    return {"ok": True}


# ---------------- notifikasi HP (Web Push) ----------------
class PushKeys(BaseModel):
    p256dh: str = Field(min_length=20, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


class PushSubBody(BaseModel):
    endpoint: str = Field(max_length=2048)
    keys: PushKeys


class PushEndpointBody(BaseModel):
    endpoint: str | None = Field(default=None, max_length=2048)


def _webpush(request: Request):
    wp = ctx_of(request).webpush
    if wp is None or not wp.enabled:
        raise HTTPException(503, "notifikasi HP nonaktif di vest (webpush.enabled / log)")
    return wp


@router.get("/api/push")
async def push_info(request: Request):
    ctx = ctx_of(request)
    wp = ctx.webpush
    on = bool(wp and wp.enabled)
    return {"enabled": on, "public_key": wp.public_key if on else "",
            "devices": len(await ctx.db.push_sub_list()), "pending": wp.pending if on else 0}


@router.post("/api/push/subscribe")
async def push_subscribe(body: PushSubBody, request: Request):
    from ..outputs.webpush import valid_endpoint
    _webpush(request)
    if not valid_endpoint(body.endpoint):
        raise HTTPException(400, "endpoint push tidak valid")
    ctx = ctx_of(request)
    await ctx.db.push_sub_upsert(body.endpoint, body.keys.p256dh, body.keys.auth,
                                 request.headers.get("user-agent", "")[:200], ctx.cfg.now_iso(),
                                 request.state.device["id"] or "")
    return {"ok": True, "devices": len(await ctx.db.push_sub_list())}


@router.post("/api/push/unsubscribe")
async def push_unsubscribe(body: PushEndpointBody, request: Request):
    ctx = ctx_of(request)
    removed = await ctx.db.push_sub_delete(body.endpoint) if body.endpoint else False
    return {"ok": True, "removed": removed, "devices": len(await ctx.db.push_sub_list())}


@router.post("/api/push/test")
async def push_test(body: PushEndpointBody, request: Request):
    """Kirim langsung (tanpa antre) agar hasil uji terlihat. endpoint kosong = semua HP."""
    res = await _webpush(request).send_test(body.endpoint)
    if not res["sent"] and not res["failed"] and not res["removed"]:
        raise HTTPException(400, "belum ada HP yang mengaktifkan notifikasi")
    return res


@router.post("/api/test/panic")
async def test_panic(request: Request):
    ev = await ctx_of(request).engine.emit("panic", {"source": "web_test"}, force=True)
    return ev


@router.post("/api/test/event")
async def test_event(request: Request, body: dict = Body(...)):
    typ = body.get("type")
    if typ not in SEVERITY:
        raise HTTPException(400, f"type harus salah satu {list(SEVERITY)}")
    ev = await ctx_of(request).engine.emit(typ, {"test": True, **(body.get("data") or {})}, force=True)
    return ev


# ---------------- rekam dataset ----------------
@router.get("/api/record/status")
async def record_status(request: Request):
    return ctx_of(request).recorder.status()


@router.post("/api/record/start")
async def record_start(request: Request, body: dict = Body(default={})):
    ctx = ctx_of(request)
    info = {k: str(body.get(k, ""))[:200] for k in
            ("nama", "lokasi", "cahaya", "jarak", "gerak", "benda", "relawan_id", "catatan")}
    if body.get("bagian"):                       # adegan perkelahian (tools/record_fight.py)
        info.update(bagian=str(body["bagian"])[:20], pemeran=[str(p)[:30] for p in body.get("pemeran") or []][:20])
    gps = ctx.state.get("gps")
    extra = {
        "preset_name": ctx.camera.active_preset,
        "sensor": ctx.camera.get_sensor(),
        "preprocess": ctx.camera.get_preprocess(),
        "gps_start": {"lat": gps.get("lat"), "lon": gps.get("lon"), "fix": gps.get("fix")},
        "detector_paused": bool(body.get("pause_detector", True)),
    }
    try:
        res = ctx.recorder.start(info, extra)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    ctx.reader.add_frame_callback(ctx.recorder.on_frame)
    if extra["detector_paused"]:
        ctx.pipeline.pause(True)
    request.app.state.record_limit = asyncio.create_task(_record_limit(ctx, res["session"]))    # dirujuk supaya tidak dibuang GC
    return res


async def _record_limit(ctx, session: str) -> None:
    """Rekaman yang lupa dihentikan: kartu SD penuh, dan deteksi senjata mati selama itu."""
    while ctx.recorder.active and ctx.recorder.status()["session"] == session:
        why = await asyncio.to_thread(ctx.recorder.over_limit, float(ctx.cfg.get("recorder.max_s", 1800)),
                                      float(ctx.cfg.get("recorder.min_free_mb", 1024)))
        if why:
            log.warning("rekam dataset dihentikan: %s", why)
            _stop_recording(ctx)
            return
        await asyncio.sleep(5)


def _stop_recording(ctx) -> dict:
    ctx.reader.remove_frame_callback(ctx.recorder.on_frame)
    gps = ctx.state.get("gps")
    try:
        return ctx.recorder.stop({"gps_end": {"lat": gps.get("lat"), "lon": gps.get("lon"), "fix": gps.get("fix")}})
    finally:
        ctx.pipeline.pause(False)


@router.post("/api/record/stop")
async def record_stop(request: Request):
    try:
        return _stop_recording(ctx_of(request))
    except RuntimeError as e:
        raise HTTPException(409, str(e))


# ---------------- pustaka suara ----------------
@router.get("/api/sounds")
async def list_sounds(request: Request):
    return await asyncio.to_thread(ctx_of(request).sounds.list)


@router.post("/api/sounds")
async def upload_sound(request: Request, name: str = Query(..., min_length=1, max_length=60),
                       overwrite: bool = False, enhance: bool = True):
    """Body = isi file audio mentah (WAV/MP3/M4A/WebM/OGG...), dikonversi ke WAV."""
    ctx = ctx_of(request)
    data = await request.body()
    try:
        return await asyncio.to_thread(ctx.sounds.add, name, data, overwrite, enhance)
    except SoundError as e:
        raise HTTPException(400, str(e))


@router.get("/api/sounds/{sound_id}/file")
async def sound_file(sound_id: str, request: Request):
    p = ctx_of(request).sounds.resolve(sound_id)
    if p is None:
        raise HTTPException(404, "suara tidak ditemukan")
    return FileResponse(p, media_type="audio/wav")


@router.post("/api/sounds/{sound_id}/play")
async def play_sound(sound_id: str, request: Request):
    ctx = ctx_of(request)
    if not ctx.sounds.exists(sound_id):
        raise HTTPException(404, "suara tidak ditemukan")
    res = await asyncio.to_thread(ctx.speaker.self_test, sound_id)
    if not res.get("ok"):
        raise HTTPException(503, res.get("error") or "speaker gagal")
    return res


@router.post("/api/sounds/{sound_id}/enhance")
async def enhance_sound(sound_id: str, request: Request):
    try:
        return await asyncio.to_thread(ctx_of(request).sounds.reenhance, sound_id)
    except SoundError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/sounds/{sound_id}")
async def delete_sound(sound_id: str, request: Request):
    ctx = ctx_of(request)
    if sound_id in automation_blocks.sounds_in(ctx.automation.current_workspace()):
        raise HTTPException(409, "suara masih dipakai di aturan Otomasi; hapus/ganti bloknya dulu")
    try:
        await asyncio.to_thread(ctx.sounds.delete, sound_id)
    except SoundError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


# ---------------- otomasi (aturan Blockly) ----------------
async def _automation_view(ctx) -> dict:
    au = ctx.automation
    sounds = await asyncio.to_thread(ctx.sounds.list)
    zones = await ctx.db.list_zones()
    return {**au.status(), "workspace": au.current_workspace(), "is_default": au.is_default,
            "catalog": automation_blocks.catalog(sounds, zones)}


@router.get("/api/automation")
async def get_automation(request: Request):
    return await _automation_view(ctx_of(request))


@router.put("/api/automation")
async def put_automation(request: Request, body: dict = Body(...)):
    ctx = ctx_of(request)
    ws = body.get("workspace")
    if ws is None:
        ws = ctx.automation.workspace
    warnings, errors = await ctx.automation.save(bool(body.get("enabled")), ws)
    if errors:
        raise HTTPException(400, {"errors": errors, "warnings": warnings})
    return await _automation_view(ctx)


@router.post("/api/automation/reset")
async def reset_automation(request: Request):
    ctx = ctx_of(request)
    await ctx.automation.save(ctx.automation.enabled, None)
    return await _automation_view(ctx)


@router.get("/api/automation/log")
async def automation_log(request: Request):
    return list(reversed(ctx_of(request).automation.run_log))
