"""Mikrofon vest: penampung, dengar langsung, rekaman kejadian."""
import asyncio
import shutil
import subprocess
import threading
import time
from array import array

import pytest
from starlette.testclient import TestClient

from guardian.audio.clips import ClipRecorder, wants_clip
from guardian.audio.listen import ListenManager, is_local, ulaw8k
from guardian.audio.mic import RATE, MicHub
from guardian.bus import Bus
from guardian.config import Config
from guardian.context import AppContext
from guardian.ingest import usb_protocol as P
from guardian.ingest.usb_camera import UsbCamera
from guardian.state import State
from guardian.storage.db import Database
from guardian.storage.snapshots import AudioStore

N = 512


def hub(**mic):
    cfg = Config({"mic": {"clip_before_s": 1, "clip_after_s": 1, "mute_tail_s": 0.05, **mic}})
    sent, sounding = [], [False]
    h = MicHub(cfg, State(), lambda c: sent.append(c) or True, lambda: sounding[0])
    h.sent, h.sound = sent, sounding
    return h


def pcm(value, n=N):
    return array("h", [value] * n).tobytes()


def test_gap_becomes_silence_and_reboot_clears_buffer():
    h = hub()
    h.push(0, pcm(1))
    h.push(N * 2, pcm(3))                                  # satu paket hilang
    got = array("h", h.slice(0, h.position()))
    assert list(got[::N]) == [1, 0, 3] and h.position() == 3 * N and h.lost == N
    h.push(0, pcm(7))                                       # XIAO reboot: suara lama tidak disambung
    assert set(array("h", h.slice(0, h.position()))) == {7}
    h.push(0xFFFFFFFF - N + 1, pcm(8))
    h.push(0, pcm(9))                                       # nomor sampel berputar di 2^32
    assert list(array("h", h.slice(0, h.position()))[::N]) == [8, 9]


def test_buffer_is_bounded_and_disabled_mic_keeps_nothing():
    h = hub()
    for i in range(400):
        h.push(i * N, pcm(i))
    assert len(h._buf) == int(h.keep_s * RATE) * 2
    end = h.position()
    assert array("h", h.slice(end - N, end))[0] == 399
    h.cfg.set("mic.enabled", False)
    h.apply()
    assert h.sent[-1] == {"mic": False} and h.slice(0, end) == b"" and not h.live
    h.push(0, pcm(5))
    assert h.slice(0, h.position() + N) == b""


def test_muted_while_speaker_sounds_and_shortly_after():
    h, got = hub(), []
    h.add_listener(lambda data, muted: got.append(muted))
    h.push(0, pcm(1))
    h.sound[0] = True
    h.push(N, pcm(1))
    h.sound[0] = False
    h.push(2 * N, pcm(1))
    time.sleep(0.06)
    h.push(3 * N, pcm(1))
    assert got == [False, True, True, False]


def test_usb_audio_packet_reaches_hub():
    cam, h = UsbCamera("/dev/null", State()), hub()
    cam.on_audio = h.push
    for typ, payload in P.Decoder().feed(P.encode(P.T_AUDIO, P.encode_audio(1000, pcm(42)))):
        cam.handle(typ, payload)
    assert h.slice(0, N) == pcm(42)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg tidak ada")
def test_ulaw_matches_ffmpeg():
    samples = array("h", [v for v in range(-32768, 32768, 7) for _ in (0, 1)])   # pasangan sama: rata-rata = nilainya
    ref = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", "8000", "-ac", "1", "-i", "pipe:0",
                          "-f", "mulaw", "pipe:1"], input=samples[::2].tobytes(), capture_output=True, check=True).stdout
    mine = ulaw8k(samples.tobytes())
    assert len(mine) == len(ref)
    decode = [(-1 if u & 0x80 == 0 else 1) * ((((~u & 0x0F) << 3) + 132 << ((~u & 0x70) >> 4)) - 132) for u in range(256)]
    # pembulatan boleh beda satu langkah kuantisasi, tetapi tidak lebih
    assert max(abs(decode[a] - decode[b]) for a, b in zip(mine, ref)) <= 1024
    assert sum(a != b for a, b in zip(mine, ref)) < len(ref) * 0.03


def test_local_detection():
    assert is_local({"guideo_local": True, "client": ("8.8.8.8", 1)})
    assert is_local({"client": ("192.168.60.20", 1)})
    assert not is_local({"client": ("114.10.1.2", 1)}) and not is_local({"client": None})


def test_clip_choice():
    assert wants_clip({"type": "panic", "severity": 3}) and wants_clip({"type": "scream", "severity": 1})
    assert not wants_clip({"type": "camera_offline", "severity": 2}) and not wants_clip({"type": "listen", "severity": 1})


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg tidak ada")
def test_clip_recorded_saved_and_sent(tmp_path):
    async def go():
        h = hub()
        db = Database(tmp_path / "g.db", h.cfg.tz)
        await db.init()
        bus, store = Bus(), AudioStore(tmp_path / "audio")
        updates, sent = [], []
        bus.on("event_update", updates.append)

        class Tg:
            enabled = True

            async def send_clip(self, rel, caption):
                sent.append((rel, caption))
        clips = ClipRecorder(h.cfg, h, store, db, bus, Tg(), lambda ev_id: ev_id == "a1")
        ev = {"id": "a1", "ts": "2027-01-01T10:00:00+07:00", "type": "panic", "severity": 3}
        clips.on_event(ev)                                  # mikrofon belum mengirim suara: tidak ada rekaman
        assert not clips._tasks
        stop = threading.Event()

        def feed():
            for i in range(10 ** 6):
                if stop.is_set():
                    return
                h.push(i * N, pcm(1000 if i % 2 else -1000))
                time.sleep(N / RATE)
        threading.Thread(target=feed, daemon=True).start()
        await asyncio.sleep(1.2)
        other = {**ev, "id": "a2", "type": "weapon", "severity": 2}
        for e in (ev, other):
            await db.insert_event({**e, "data": {}})
            clips.on_event(e)                               # kejadian beruntun: satu rekaman
        await asyncio.gather(*clips._tasks)
        stop.set()
        rel = updates[0]["audio"]
        assert [u["id"] for u in updates] == ["a1", "a2"] and {u["audio"] for u in updates} == {rel}
        assert (await db.get_event("a2"))["audio"] == rel
        assert len(sent) == 1 and sent[0][0] == rel and "PANIC" in sent[0][1]
        await db.close()
        return store.resolve(rel)
    path = asyncio.run(go())
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name:format=duration", "-of", "csv=p=0",
                          str(path)], capture_output=True, text=True).stdout.split()
    assert out[0] == "opus" and 1.8 < float(out[1]) < 2.1


# ---------------- dengar langsung ----------------
class Engine:
    def __init__(self):
        self.events = []

    async def emit(self, type_, data=None, **kw):
        self.events.append((type_, data))


@pytest.fixture
def web(tmp_path):
    from guardian.api.main import create_app
    h = hub(listen_max_s=0.5)
    cfg = h.cfg
    cfg.set("storage", {"db": str(tmp_path / "g.db")})
    cfg.env["WEB_PASSWORD_HASH"] = ""
    cfg.env["SESSION_SECRET"] = "uji"
    ctx = AppContext(cfg=cfg, state=State(), bus=Bus(), db=None, snapshots=None, audio=AudioStore(tmp_path / "audio"))
    ctx.mic, ctx.engine = h, Engine()
    played = []

    class Sp:
        def play(self, name, priority=1):
            played.append(name)
    ctx.listen = ListenManager(cfg, ctx.state, h, Sp())
    app = create_app(ctx)
    with TestClient(app) as c:
        c.ctx, c.played, c.app_ = ctx, played, app
        stop = threading.Event()

        def feed():
            i = 0
            while not stop.is_set():
                h.push(i * N, pcm(1000))
                i += 1
                time.sleep(0.01)
        threading.Thread(target=feed, daemon=True).start()
        time.sleep(0.05)
        yield c
        stop.set()


def test_listen_streams_logs_and_ends(web):
    with web.websocket_connect("/ws/listen") as ws:         # klien TestClient bukan alamat IP -> dianggap internet
        head = ws.receive_json()
        assert (head["codec"], head["rate"]) == ("ulaw", 8000)
        assert ws.receive_bytes() == ulaw8k(pcm(1000, 4 * N))
        assert web.ctx.state.value("mic", "listening")
        with web.websocket_connect("/ws/listen") as second:
            assert second.receive()["code"] == 4409
        while True:                                          # batas listen_max_s
            msg = ws.receive()
            if msg.get("text"):
                assert '"done"' in msg["text"]
                break
    assert web.played == ["listen.wav"] and web.ctx.engine.events == [("listen", {"via": "internet"})]
    time.sleep(0.05)
    assert not web.ctx.state.value("mic", "listening") and not web.ctx.mic._listeners


def test_listen_local_is_pcm_and_silent_while_speaker_sounds(web):
    from guardian.api.tls import mark_local
    web.ctx.mic.sound[0] = True
    with TestClient(mark_local(web.app_)) as c, c.websocket_connect("/ws/listen") as ws:
        assert ws.receive_json()["codec"] == "pcm"
        assert ws.receive_bytes() == bytes(2 * N * 2)
        ws.send_text("stop")


def test_listen_refused(web):
    web.ctx.cfg.set("mic.enabled", False)
    with web.websocket_connect("/ws/listen") as ws:
        m = ws.receive()
        assert m["code"] == 4503 and "Pengaturan" in m["reason"]
    web.ctx.cfg.set("mic.enabled", True)
    web.app_.state.auth.enabled = True
    web.app_.state.auth.password_hash = "x"
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect) as e, web.websocket_connect("/ws/listen") as ws:
        ws.receive()
    assert e.value.code == 4401
    assert web.get("/audio/x.ogg").status_code == 401


def test_mic_settings_reject_unknown_sensitivity(tmp_path):
    from guardian.config import Config
    cfg = Config({"mic": {"enabled": True, "sensitivity": "normal", "model": "x.onnx"}}, tmp_path)
    assert cfg.validate_overrides({"mic": {"sensitivity": "asal", "model": "lain.onnx"}}) == {}
    good = {"mic": {"sensitivity": "mati", "enabled": False}}
    assert cfg.validate_overrides(good) == good
