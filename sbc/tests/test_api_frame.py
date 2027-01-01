"""/api/frame: preview raw langsung dari UsbCamera (tidak menunggu pipeline vision)."""
import threading
import time
from types import SimpleNamespace

from starlette.testclient import TestClient

from guardian.config import Config
from guardian.context import AppContext
from guardian.ingest.usb_camera import UsbCamera
from guardian.state import State


class _Pipeline:
    def __init__(self):
        self.calls = 0

    def latest(self, view="processed"):
        self.calls += 1
        return b"PROC", 7


def _app(tmp_path):
    from guardian.api.main import create_app
    cfg = Config({"storage": {"db": str(tmp_path / "g.db")}, "api": {"stream_max_fps": 12}}, tmp_path)
    cfg.env["WEB_PASSWORD_HASH"] = ""
    (tmp_path / "web").mkdir(exist_ok=True)
    ctx = AppContext(cfg=cfg, state=State(), bus=None, db=None, snapshots=None)
    ctx.reader = UsbCamera("/dev/null", ctx.state)  # tidak di-start; frame disuntik via _publish
    ctx.pipeline = _Pipeline()
    return create_app(ctx), ctx


def test_frame_raw_comes_from_reader_and_waits_for_new(tmp_path):
    app, ctx = _app(tmp_path)
    with TestClient(app) as c:
        assert c.get("/api/frame?view=raw").status_code == 503      # belum ada frame
        ctx.reader._publish(b"F1")
        r = c.get("/api/frame?view=raw&after=-1")
        assert r.status_code == 200 and r.content == b"F1"
        seq = int(r.headers["x-seq"])
        assert r.headers["x-max-fps"] == "12.0"
        assert ctx.pipeline.calls == 0                               # raw tidak menyentuh pipeline

        # frame baru datang saat permintaan sedang menunggu -> langsung dikirim (tanpa polling)
        threading.Timer(0.2, ctx.reader._publish, args=(b"F2",)).start()
        t0 = time.monotonic()
        r = c.get(f"/api/frame?view=raw&after={seq}")
        assert r.content == b"F2" and int(r.headers["x-seq"]) == seq + 1
        assert time.monotonic() - t0 < 1.0
        assert ctx.reader._callbacks == []                           # callback dilepas lagi

        r = c.get("/api/frame?view=processed")
        assert r.content == b"PROC" and ctx.pipeline.calls >= 1

        # CPU panas: fps preview turun bertahap dari 12 ke stream_hot_fps (bawaan 8)
        ctx.state.update("vision", thermal_level=0.5)
        assert c.get("/api/frame?view=raw").headers["x-max-fps"] == "10.0"
        ctx.state.update("vision", thermal_level=1.0)
        assert c.get("/api/frame?view=raw").headers["x-max-fps"] == "8.0"
        ctx.camera = SimpleNamespace(sensor={"fps": 5})               # stream XIAO lebih lambat: tidak ada yang perlu direm
        assert c.get("/api/frame?view=raw").headers["x-max-fps"] == "5.0"
