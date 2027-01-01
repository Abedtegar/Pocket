"""Vest sungguhan (API + login + HTTPS guardian) tanpa sensor, untuk menguji modul core APK.

argumen: FOLDER PORT_HTTPS PORT_HTTP. Perintah lewat stdin: "alarm ID" | "ack ID" | "simpan ID" (hanya ke riwayat) | "rekam ID",
"tak_dijawab x" (panggilan darurat berhenti karena batas waktu),
"yolo x" (siapa yang mendeteksi + hasil HP terakhir), "kode x" (kode BLE baru), "lepas x" (HP anak), "hp x" (state HP anak + panic terakhir), "jawab x", "suara x", "panggilan x"
(panggilan darurat); semua ini menjawab satu baris.
"""
import asyncio
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "sbc"))

import bcrypt  # noqa: E402
import uvicorn  # noqa: E402

from guardian.api import tls  # noqa: E402
from guardian.api.main import create_app  # noqa: E402
from guardian.bus import Bus  # noqa: E402
from guardian.child import ChildLink  # noqa: E402
from guardian.config import Config  # noqa: E402
from guardian.context import AppContext  # noqa: E402
from guardian import emergency as em  # noqa: E402
from guardian.storage.snapshots import AudioStore  # noqa: E402
from guardian.devices import Devices  # noqa: E402
from guardian.engine.event_engine import EventEngine  # noqa: E402
from guardian.state import State  # noqa: E402
from guardian.storage.db import Database  # noqa: E402
from guardian.vision.assist import PhoneAssist, settings_for  # noqa: E402
from guardian.vision.preprocess import Preprocessor  # noqa: E402

d, tls_port, port = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])


class Camera:
    """Selalu ada frame baru."""
    jpeg, n = None, 0

    def latest(self):
        self.n += 1
        return self.jpeg, 0.0, self.n


async def main():
    if not (d / "cert.pem").exists():
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                        "-days", "2", "-subj", "/CN=vest.test", "-addext", "subjectAltName=DNS:vest.test",
                        "-keyout", d / "key.pem", "-out", d / "cert.pem"], check=True, capture_output=True)
    (d / "web").mkdir(exist_ok=True)
    (d / "web" / "index.html").write_text("halaman vest")
    repo = Path(__file__).resolve().parents[5]
    cfg = Config({"storage": {"db": "g.db"},
                  "vision": {"enabled": True, "model": str(repo / "model/hasil_v6/yolov5n_gunting_pisau_v6_320x256.onnx"),
                             "names": ["gunting", "pisau"], "classes": ["gunting", "pisau"], "assist": {"late_s": 2},
                             "adaptive": {"enabled": True, "wake_conf": 0.25}},
                  "api": {"https": {"host": "127.0.0.1", "port": tls_port, "cert": "cert.pem", "key": "key.pem"}}}, d)
    cfg.env.update(WEB_PASSWORD_HASH=bcrypt.hashpw(b"rahasia", bcrypt.gensalt(4)).decode(), SESSION_SECRET="uji")
    ctx = AppContext(cfg=cfg, state=State(), bus=Bus(), db=Database(d / "g.db", cfg.tz), snapshots=None)
    ctx.bus.bind(asyncio.get_running_loop())
    await ctx.db.init()
    ctx.devices = Devices(ctx.db)
    await ctx.devices.load()
    ctx.child = ChildLink(cfg, ctx.state, ctx.db)
    await ctx.child.load()
    ctx.engine = EventEngine(cfg, ctx.state, ctx.bus, ctx.db, snapshots=None, telegram=None, speaker=None,
                             frame_source=lambda: None)
    async def fake_opus(data, fmt="s16le"):     # tanpa ffmpeg
        return b"OggS" + bytes(data)
    em.encode_opus = fake_opus
    ctx.audio = AudioStore(d / "audio")
    ctx.emergency = ctx.engine.emergency = em.Emergency(cfg, ctx.db, ctx.bus, store=ctx.audio)
    ctx.bus.on("event", ctx.emergency.on_event)
    ctx.bus.on("event_update", ctx.emergency.on_update)
    ctx.reader, ctx.preprocessor = Camera(), Preprocessor()
    photo = d / "kamera.jpg"
    ctx.reader.jpeg = photo.read_bytes() if photo.exists() else None
    ctx.assist = PhoneAssist(cfg, ctx.state, ctx.preprocessor)
    parent = None                                # HP orang tua yang menjawab
    app = create_app(ctx)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", timeout_keep_alive=1))
    asyncio.create_task(server.serve())
    asyncio.create_task(tls.run(cfg, app))
    for p in (tls_port, port):
        while True:
            try:
                (await asyncio.open_connection("127.0.0.1", p))[1].close()
                break
            except OSError:
                await asyncio.sleep(0.05)
    print("siap", flush=True)
    while line := await asyncio.to_thread(sys.stdin.readline):
        cmd, id_ = line.split()
        if cmd == "ack":
            await ctx.db.ack_event(id_)
            ctx.bus.publish("event_update", {"id": id_, "acknowledged": True})
            continue
        if cmd == "tak_dijawab":                 # panggilan berhenti karena batas waktu
            ctx.emergency._end("timeout")
            continue
        if cmd == "rekam":
            rel = ctx.audio.save(b"OggS", id_, cfg.now())
            ctx.bus.publish("recording", em.recording({"id": id_, "ts": cfg.now_iso(), "type": "panic", "audio": rel}))
            continue
        if cmd == "kode":
            code = ctx.child.new_code()
            ctx.child.code_sent(code)
            print(code.hex(), flush=True)
            continue
        if cmd == "jawab":                       # orang tua menjawab dan mengirim 320 byte suara
            parent = ctx.emergency.join({"id": "u", "name": "HP Ibu"})
            ctx.emergency.answer(parent)
            print(ctx.emergency.to_child(parent, b"\x33" * 320), flush=True)
            continue
        if cmd == "suara":                       # byte pertama suara anak yang sampai ke orang tua
            while not isinstance(x := await parent.queue.get(), bytes):
                pass
            print(x[0], flush=True)
            continue
        if cmd == "yolo":
            last = None
            while not ctx.assist.results.empty():
                last = ctx.assist.results.get()[1]
            print(json.dumps({**ctx.state.value("vision", "assist"), "last": last}), flush=True)
            continue
        if cmd == "atur":                        # pengelola mengganti pengaturan YOLO HP anak: "atur kunci=nilai"
            key, value = id_.split("=")
            new = {**settings_for("child", ctx.child.yolo), key: json.loads(value)}
            await ctx.child.set_yolo(new)
            ctx.assist.unblock("child")
            print(json.dumps(new), flush=True)
            continue
        if cmd == "panggilan":
            print(json.dumps(ctx.emergency.view()), flush=True)
            continue
        if cmd == "lepas":
            await ctx.child.unpair()
            print("lepas", flush=True)
            continue
        if cmd == "hp":
            evs = [e for e in await ctx.db.list_events(limit=5) if e["type"] == "panic"]
            print(json.dumps({**ctx.state.get("child"), "panic": evs[0] if evs else None}), flush=True)
            continue
        ev = {"id": id_, "ts": cfg.now_iso(), "type": "panic", "severity": 3, "data": {}, "lat": None, "lon": None,
              "loc_src": "none", "snapshot": None, "notified": False, "acknowledged": False}
        await ctx.db.insert_event(ev)
        if cmd == "alarm":
            ctx.bus.publish("event", ev)
    server.force_exit = True


asyncio.run(main())
