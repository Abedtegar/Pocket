"""Entry point: python -m guardian

Menyalakan semua komponen dalam satu proses asyncio; komponen blocking/CPU-bound
(kamera, GPS, tombol panic, speaker) berjalan di thread sendiri, dan vision di proses sendiri (vision/worker.py).
"""
from __future__ import annotations

import asyncio
import logging
import signal
import os
import shutil
import sys
import time

import uvicorn

from .bus import Bus
from .config import load_config
from .child import ChildLink
from .context import AppContext
from .emergency import Emergency
from .devices import Devices
from .audio.clips import ClipRecorder
from .audio.listen import ListenManager
from .audio.mic import MicHub
from .audio.monitor import SoundMonitor
from .engine.event_engine import EventEngine
from .engine.rules import RuleRunner
from .fight.monitor import FightMonitor
from .ingest.usb_camera import UsbCamera
from .location import LocationPicker
from .automation.runner import AutomationRunner
from .outputs.sound_library import SoundLibrary
from .outputs.talk import TalkManager
from .outputs.speaker import Speaker
from .outputs.telegram import Telegram
from .outputs.webpush import WebPush
from .recorder import DatasetRecorder
from .sensors import modem, netcheck
from .sensors.band import BandClient
from .sensors.beacon import Beacon
from .sensors.speedtest import SpeedTest
from . import sysinfo
from .state import State
from .storage.db import Database
from .storage.snapshots import AudioStore, ClipStore, SnapshotStore
from .vision.assist import PREFER_KEY, PhoneAssist
from .vision.camera_presets import CameraManager
from .vision.pipeline import VisionPipeline
from .vision.preprocess import PreprocessConfig, Preprocessor

log = logging.getLogger("guardian")
START_MAX_S = 240.0
PHOTO_MAX_AGE_S = 10.0  # foto panic/otomasi lebih tua dari ini tidak dilampirkan


async def announce_ready(ctx: AppContext) -> None:
    """Putar nada 'sistem siap' sekali, setelah kamera online atau lewat `speaker.ready_wait_camera_s`."""
    cfg, sp = ctx.cfg, ctx.speaker
    sound = cfg.get("speaker.ready_sound", "ready.wav")
    if not sound or not sp.enabled:
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + float(cfg.get("speaker.ready_wait_camera_s", 30))
    while not ctx.state.value("camera", "online") and loop.time() < deadline:
        await asyncio.sleep(1)
    log.info("sistem siap (kamera %s) -> putar %s",
             "online" if ctx.state.value("camera", "online") else "belum online", sound)
    sp.play(sound, priority=0)


async def watchdog_task(ready: asyncio.Event) -> None:
    """Loop macet, atau start yang tidak pernah selesai -> systemd memulai ulang (WatchdogSec di guardian.service)."""
    t0 = time.monotonic()
    while ready.is_set() or time.monotonic() - t0 < START_MAX_S:
        sysinfo.notify_systemd("WATCHDOG=1")
        await asyncio.sleep(20)
    log.critical("belum selesai start setelah %.0f s", START_MAX_S)


async def retention_task(ctx: AppContext) -> None:
    while True:
        days = int(ctx.cfg.get("storage.retention_days", 7))
        try:
            for store in (ctx.snapshots, ctx.audio, ctx.clips):
                await asyncio.to_thread(store.purge, days, ctx.cfg.now())
            await ctx.db.purge_samples(days)
        except Exception:
            log.exception("retensi gagal")
        await asyncio.sleep(6 * 3600)


async def status_log_task(ctx: AppContext) -> None:
    """Ringkasan berkala di log (kriteria M4: fps, bpm, koordinat, V/A/W)."""
    while True:
        await asyncio.sleep(10)
        st = ctx.state.snapshot()
        p, g, h, v = st["power"], st["gps"], st["hr"], st["vision"]
        log.info("stream %.1f fps | vision %.1f fps | bpm %s%s | gps %s | batt %s V %s A %s W %s%% | net %s | kamera %s | band %s",
                 st["stream"]["fps"], v["fps"], h["bpm"], "" if h["finger"] else " (no finger)",
                 f"{g['lat']},{g['lon']} ({g['src']}) sats={g['sats']}" if g["fix"] else "no-fix",
                 p["voltage"], p["current_a"], p["power_w"], p["pct"],
                 "ok" if st["net"]["internet"] else "down",
                 "ok" if st["camera"]["online"] else st["camera"]["offline_reason"],
                 "ok" if st["band"]["online"] else st["band"]["offline_reason"] or "nonaktif")


async def amain() -> None:
    cfg = load_config()
    logging.basicConfig(level=getattr(logging, str(cfg.get("logging.level", "INFO")).upper(), logging.INFO),
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    # httpx/httpcore mencatat URL lengkap per request; URL Telegram berisi token bot -> jangan sampai ke journal
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    sysinfo.limit_cpu(cfg.get("system.cpu_max_mhz"))
    loop = asyncio.get_running_loop()
    ready = asyncio.Event()
    tasks: list[asyncio.Task] = [asyncio.create_task(watchdog_task(ready), name="watchdog")]
    bus = Bus()
    bus.bind(loop)
    state = State()

    # ---- storage + pengaturan dari web ----
    db = Database(cfg.path(cfg.get("storage.db", "data/guardian.db")), cfg.tz)
    await db.init()
    overrides = await db.get_setting("config_overrides", {})
    if overrides:
        cfg.merge(cfg.validate_overrides(overrides))
        log.info("pengaturan dari web dimuat: %s", list(overrides))
    snapshots = SnapshotStore(cfg.path(cfg.get("storage.snapshot_dir", "data/snapshots")))
    audio = AudioStore(cfg.path(cfg.get("storage.audio_dir", "data/audio")))
    video = ClipStore(cfg.path(cfg.get("storage.clip_dir", "data/clips")))
    ctx = AppContext(cfg=cfg, state=state, bus=bus, db=db, snapshots=snapshots, audio=audio, clips=video)
    ctx.devices = Devices(db)
    await ctx.devices.load()

    # ---- output ----
    ctx.sounds = SoundLibrary(cfg.path(cfg.get("speaker.sounds_dir", "sounds")),
                              cfg.path(cfg.get("automation.sounds_dir", "data/sounds")),
                              max_bytes=int(float(cfg.get("automation.max_sound_mb", 10)) * 1024 * 1024),
                              max_seconds=float(cfg.get("automation.max_sound_s", 60)),
                              target_lufs=float(cfg.get("automation.sound_target_lufs", -10)),
                              max_gain_db=float(cfg.get("automation.sound_max_gain_db", 12)))
    vol = cfg.get("speaker.volume_pct")
    ctx.speaker = Speaker(cfg.get("speaker.device", "default"), cfg.path(cfg.get("speaker.sounds_dir", "sounds")),
                          enabled=bool(cfg.get("speaker.enabled", True)),
                          volume_pct=None if vol is None else int(vol),
                          mixer_control=cfg.get("speaker.mixer_control") or None, library=ctx.sounds,
                          preroll_ms=int(cfg.get("speaker.preroll_ms", 0) or 0),
                          card=cfg.get("speaker.card") or None)
    ctx.speaker.start()
    ctx.talk = TalkManager(cfg, state, ctx.speaker)
    ctx.telegram = Telegram(cfg, db, snapshots, audio)
    # notifikasi HP: setiap event yang memunculkan pop-up alarm di aplikasi (lihat outputs/webpush.py)
    ctx.webpush = WebPush(cfg, db, cfg.path(cfg.get("webpush.key_file", "data/vapid_private.pem")))
    await ctx.webpush.load()
    bus.on("event", ctx.webpush.on_event)

    # ---- kamera + vision ----
    ctx.reader = UsbCamera(cfg.get("camera.port", "/dev/guardian-cam"), state, bus)
    ctx.preprocessor = Preprocessor(PreprocessConfig.from_dict(cfg.get("camera.preprocess", {})))
    state.update("vision", enabled=bool(cfg.get("vision.enabled", True)))

    def vision_ready(error: str | None) -> None:
        state.update("vision", model_ok=error is None, error=error)

    if cfg.get("vision.process", True):
        from .vision.worker import WorkerClient
        processor = WorkerClient(cfg.section("vision"), cfg.base_dir, vision_ready)
    else:
        from .vision.detector import Detector
        from .vision.processor import FrameProcessor
        detector = None
        try:
            detector = Detector(cfg.section("vision"), cfg.base_dir)
            vision_ready(None)
        except Exception as e:
            log.error("detector tidak aktif: %s", e)
            vision_ready(str(e))
        processor = FrameProcessor(detector)

    def frame_source():
        return ctx.reader.latest_fresh(PHOTO_MAX_AGE_S)

    ctx.engine = EventEngine(cfg, state, bus, db, snapshots, ctx.telegram, ctx.speaker, frame_source)
    ctx.assist = PhoneAssist(cfg, state, ctx.preprocessor)
    ctx.assist.prefer = await db.get_setting(PREFER_KEY)
    ctx.pipeline = VisionPipeline(cfg, state, ctx.reader, ctx.preprocessor, processor,
                                  ctx.engine.on_detection_threadsafe,
                                  on_dets=lambda m: bus.publish_threadsafe("dets", m), assist=ctx.assist)
    ctx.pipeline.start()

    # ---- preset kamera ----
    ctx.camera = CameraManager(cfg, db, ctx.preprocessor, ctx.reader)
    await ctx.camera.load()
    bus.on("camera_online", lambda _msg: ctx.camera.resend_sensor())

    # ---- mikrofon (lewat USB kamera) ----
    if shutil.which("ffmpeg") is None:      # dikabarkan ke orang tua oleh engine/rules.faults
        state.update("mic", ffmpeg=False)
        log.error("ffmpeg tidak terpasang: rekaman darurat, rekaman alarm, dan unggah suara tidak akan berfungsi")
    ctx.mic = MicHub(cfg, state, ctx.reader.send_cmd, lambda: ctx.speaker.sounding or ctx.talk.active)
    ctx.reader.on_audio = ctx.mic.push
    ctx.listen = ListenManager(cfg, state, ctx.mic, ctx.speaker)
    ctx.emergency = ctx.engine.emergency = Emergency(cfg, db, bus, ctx.mic, ctx.talk, audio, ctx.telegram, ctx.engine.sent_to_telegram)
    bus.on("event", ctx.emergency.on_event)
    bus.on("event_update", ctx.emergency.on_update)
    clips = ClipRecorder(cfg, ctx.mic, audio, db, bus, ctx.telegram, ctx.engine.sent_to_telegram, skip=ctx.emergency.owns)
    bus.on("event", clips.on_event)
    bus.on("camera_online", lambda _msg: ctx.mic.apply())
    tasks.append(asyncio.create_task(ctx.mic.watch(), name="mic"))

    # ---- deteksi perkelahian (fitur tambahan, bawaan mati) ----
    ctx.fight = FightMonitor(cfg, state, bus, db, ctx.reader, ctx.engine, ctx.emergency, video,
                             lambda: ctx.pipeline.candidate_at, lambda: ctx.camera.pre.config)
    await ctx.fight.load()
    ctx.fight.start()
    tasks.append(asyncio.create_task(ctx.fight.watch(), name="perkelahian"))

    def sound_event(type_: str, data: dict) -> None:
        loop.call_soon_threadsafe(ctx.fight.on_sound, type_)
        if not ctx.emergency.on:    # selama menyala, suaranya sudah didengar atau direkam
            ctx.engine.emit_threadsafe(type_, data)
    sound = SoundMonitor(cfg, state, ctx.mic, sound_event, lambda: ctx.pipeline.candidate_at)
    bus.on("event", sound.on_event)
    sound.start()
    ctx.reader.start()  # setelah handler terpasang, supaya sambungan pertama tidak terlewat

    # ---- sensor lain ----
    if cfg.get("gps.enabled", True):
        from .sensors.gps import GpsReader
        gps = GpsReader(cfg.get("gps.port"), int(cfg.get("gps.baud", 9600)), state)
        gps.start()
    if cfg.get("panic.enabled", True):
        from .sensors.panic_button import PanicButton
        PanicButton(cfg.get("panic.gpio_chip", "gpiochip0"), int(cfg.get("panic.line", 0)),
                    int(cfg.get("panic.debounce_ms", 20)), ctx.engine.trigger_panic_threadsafe,
                    state=state, button_type=cfg.get("panic.button_type", "no"),
                    confirm_ms=int(cfg.get("panic.confirm_ms", 100)), is_on=lambda: ctx.emergency.button_on,
                    on_hold=ctx.emergency.release_button_threadsafe,
                    off_hold_ms=int(cfg.get("panic.off_hold_ms", 2000))).start()
    if cfg.get("power.enabled", True) or cfg.get("power.fake_voltage") is not None:
        from .sensors.power import PowerMonitor
        ctx.power = PowerMonitor(cfg, state, bus)
        tasks.append(asyncio.create_task(ctx.power.run(), name="power"))

    if cfg.get("band.enabled", True):
        ctx.band = BandClient(cfg, state, bus, db)
    else:
        log.warning("band detak jantung nonaktif (band.enabled di config.yaml)")

    # ---- HP anak + lokasi terpilih ----
    ctx.child = ChildLink(cfg, state, db)
    tasks.append(asyncio.create_task(Beacon(cfg, state, ctx.child).run(), name="beacon"))
    await ctx.child.load()
    picker = LocationPicker(cfg, state)

    def update_location() -> None:
        ctx.child.expire()
        picker.update()

    # ---- aturan + tugas berkala ----
    ctx.rules = RuleRunner(cfg, state, bus, ctx.engine, db, before_tick=update_location)
    await ctx.rules.start()
    await ctx.engine.refresh_alarm()
    ctx.automation = AutomationRunner(cfg, state, ctx.engine, ctx.speaker, ctx.telegram, ctx.sounds, db,
                                      zone_source=lambda: ctx.rules.zones if ctx.rules else None)
    ctx.engine.automation = ctx.automation
    await ctx.automation.load()
    ctx.speedtest = SpeedTest(cfg, state)
    tasks += [
        asyncio.create_task(ctx.rules.periodic(), name="rules"),
        asyncio.create_task(netcheck.run(cfg, state, bus), name="netcheck"),
        asyncio.create_task(modem.run(cfg, state), name="modem"),
        asyncio.create_task(ctx.speedtest.periodic(), name="speedtest"),
        asyncio.create_task(ctx.telegram.outbox_worker(bus), name="outbox"),
        asyncio.create_task(ctx.webpush.retry_worker(), name="webpush_retry"),
        asyncio.create_task(retention_task(ctx), name="retention"),
        asyncio.create_task(status_log_task(ctx), name="status_log"),
        asyncio.create_task(ctx.automation.tick_loop(), name="automation"),
    ]
    if ctx.band:
        tasks.append(asyncio.create_task(ctx.band.run(), name="band"))
    ctx.automation.on_start()

    ctx.recorder = DatasetRecorder(cfg.path(cfg.get("recorder.dir", "dataset_raw")),
                                   cfg.path(cfg.get("recorder.log_csv", "dataset_raw/dataset_log.csv")),
                                   state, cfg.tz)

    # ---- API ----
    from .api import tls
    from .api.main import create_app
    app = create_app(ctx)
    server = uvicorn.Server(uvicorn.Config(app, host=cfg.get("api.host", "0.0.0.0"),
                                           port=int(cfg.get("api.port", 8000)), log_level="warning",
                                           timeout_keep_alive=tls.KEEP_ALIVE_S, proxy_headers=True, forwarded_allow_ips="*"))
    server.install_signal_handlers = lambda: None  # uvicorn lama: sinyal ditangani di sini

    def request_stop(*_):
        log.info("berhenti...")
        server.should_exit = True
    # signal.signal (bukan loop.add_signal_handler) agar uvicorn baru yang me-raise ulang
    # sinyal setelah serve() tetap memanggil handler ini, bukan default (yang membunuh proses)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, request_stop)

    if cfg.get("api.https.enabled", False):
        tasks.append(asyncio.create_task(tls.run(cfg, app), name="https"))
    await ctx.emergency.resume()
    tasks.append(asyncio.create_task(announce_ready(ctx), name="announce_ready"))
    if db.replaced:
        await ctx.engine.emit("fault", {"what": "Penyimpanan vest rusak dan dibuat baru. Riwayat lama hilang; periksa daftar "
                                                "perangkat, HP anak, dan zona."}, cooldown_key="fault:db")
    ready.set()
    log.info("Guardian berjalan di http://%s:%s", cfg.get("api.host"), cfg.get("api.port"))
    try:
        await server.serve()
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if ctx.recorder.active:
            ctx.recorder.stop()
        ctx.pipeline.stop()
        ctx.fight.stop()
        ctx.reader.stop()
        ctx.speaker.stop()
        await ctx.telegram.close()
        if db.conn:
            await db.close()
        log.info("selesai")


async def _run() -> None:
    try:
        await amain()
    except Exception:
        # thread kamera dan database masih hidup, jadi keluar biasa akan menggantung dan Restart=always tidak pernah bekerja
        log.exception("vest berhenti karena kesalahan")
        logging.shutdown()
        os._exit(1)


def main() -> None:
    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
