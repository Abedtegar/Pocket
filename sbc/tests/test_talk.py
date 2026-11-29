import asyncio
import time

import bcrypt
import pytest
from starlette.testclient import TestClient

from guardian.config import Config
from guardian.context import AppContext
from guardian.outputs.talk import TalkBusy, TalkManager
from guardian.state import State


def manager(tmp_path, **talk):
    cfg = Config({"talk": {"max_s": 120, "idle_s": 3, "buffer_ms": 50, **talk}}, tmp_path)
    out = tmp_path / "out.raw"
    return TalkManager(cfg, State(), speaker=None, cmd=["sh", "-c", f"cat > {out}"]), out


def test_talk_session_passes_audio(tmp_path):
    async def main():
        tm, out = manager(tmp_path)
        await tm.start(16000)
        assert tm.state.value("talk", "active") and tm.state.get("led_override")["color"] == "cyan"
        with pytest.raises(TalkBusy):
            await tm.start(16000)
        for i in range(10):
            assert await tm.feed(bytes([i]) * 640)
        info = await tm.stop()
        assert out.read_bytes() == b"".join(bytes([i]) * 640 for i in range(10))
        assert info["audio_s"] == 0.2 and not tm.state.value("talk", "active")
        assert tm.state.get("led_override")["until"] == 0
        await tm.start(16000)                         # bisa dipakai lagi setelah selesai
        await tm.stop()
    asyncio.run(main())


def test_talk_idle_and_max(tmp_path):
    async def main():
        tm, _ = manager(tmp_path, idle_s=0.1)
        await tm.start()
        await asyncio.sleep(0.2)
        assert not await tm.feed(b"\0" * 640)         # idle terlalu lama
        await tm.stop()
        tm2, _ = manager(tmp_path, max_s=0.1)
        await tm2.start()
        tm2.started = time.monotonic() - 1
        assert not await tm2.feed(b"\0" * 640)        # melewati batas sesi
        await tm2.stop()
    asyncio.run(main())


def _app(tmp_path, password_hash=""):
    from guardian.api.main import create_app
    cfg = Config({"talk": {"idle_s": 3, "buffer_ms": 50}, "storage": {"db": str(tmp_path / "g.db")}}, tmp_path)
    cfg.env["WEB_PASSWORD_HASH"] = password_hash
    (tmp_path / "web").mkdir(exist_ok=True)
    ctx = AppContext(cfg=cfg, state=State(), bus=None, db=None, snapshots=None)
    out = tmp_path / "ws.raw"
    ctx.talk = TalkManager(cfg, ctx.state, speaker=None, cmd=["sh", "-c", f"cat > {out}"])
    return create_app(ctx), ctx, out


def test_ws_talk_requires_login(tmp_path):
    app, _, _ = _app(tmp_path, bcrypt.hashpw(b"x", bcrypt.gensalt(4)).decode())
    with TestClient(app) as c:
        with pytest.raises(Exception) as e:
            with c.websocket_connect("/ws/talk") as ws:
                ws.receive_json()
        assert "4401" in repr(e.value) or getattr(e.value, "code", None) == 4401


def test_ws_talk_streams_and_rejects_second(tmp_path):
    app, ctx, out = _app(tmp_path)
    with TestClient(app) as c:
        with c.websocket_connect("/ws/talk") as ws:
            ws.send_json({"rate": 16000})
            assert ws.receive_json()["type"] == "ready"
            with c.websocket_connect("/ws/talk") as ws2:
                ws2.send_json({"rate": 16000})
                with pytest.raises(Exception) as e:
                    ws2.receive_json()
                assert getattr(e.value, "code", None) == 4409
            for _ in range(5):
                ws.send_bytes(b"\x01\x02" * 320)
            ws.send_text("stop")
            done = ws.receive_json()
            assert done["type"] == "done" and done["audio_s"] == 0.1
    assert out.read_bytes() == b"\x01\x02" * 1600
    assert not ctx.state.value("talk", "active")
