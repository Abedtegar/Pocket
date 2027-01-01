"""Band BLE: parser format standar dan alur sambung/putus lewat simulator."""
import asyncio
import struct
import sys
from pathlib import Path

import pytest

from guardian.bus import Bus
from guardian.config import Config
from guardian.sensors.band import BandClient, PairError, parse_diag, parse_hr
from guardian.state import State
from guardian.storage.db import Database

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))


def test_parse_hr():
    assert parse_hr(bytes([0x06, 78])) == (78, True)
    assert parse_hr(bytes([0x04, 78])) == (0, False)             # tidak menempel -> bpm 0
    assert parse_hr(bytes([0x07, 0x2C, 0x01])) == (300, True)    # 16-bit
    assert parse_hr(bytes([0x00, 60])) == (60, True)             # sensor tanpa info kontak
    assert parse_hr(bytes([0x16, 90, 1, 2])) == (90, True)       # ada RR-interval di belakang
    for bad in (b"", b"\x06", b"\x07\x50"):
        with pytest.raises(ValueError):
            parse_hr(bad)


def test_parse_diag():
    assert parse_diag(struct.pack("<Ib", 80000, -61)) == (80000, -61)
    assert parse_diag(struct.pack("<I", 5)) == (5, None)


def test_connect_lift_disconnect_reconnect():
    from fake_vest import FakeBand

    async def until(cond, timeout=5):
        for _ in range(int(timeout / 0.02)):
            if cond():
                return
            await asyncio.sleep(0.02)
        raise AssertionError("waktu habis")

    async def run():
        band = FakeBand(port=0, interval=0.02)
        band.start()
        state, bus, got = State(), Bus(), []
        bus.bind(asyncio.get_running_loop())
        bus.on("hr", got.append)
        cfg = Config({"band": {"address": f"tcp:127.0.0.1:{band.port}", "reconnect_s": 0.05}})
        task = asyncio.create_task(BandClient(cfg, state, bus).run())
        await until(lambda: got and got[-1]["finger"] and 70 < got[-1]["bpm"] < 90)
        await until(lambda: state.value("band", "rssi") == -60 and state.value("band", "batt_pct") == 82)
        assert state.value("hr", "ir") == 80000 and state.value("band", "connected")
        band.finger = False
        await until(lambda: got[-1] | {"ts": 0} == {"bpm": 0, "finger": False, "ts": 0})
        band.on = False
        await until(lambda: not state.value("band", "connected"))
        assert state.value("band", "rssi") is None
        band.on = band.finger = True
        n = len(got)
        await until(lambda: len(got) > n and state.value("band", "connected"))
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        band.stop()

    asyncio.run(run())


def test_pair_switch_and_release_from_app(tmp_path):
    """Tanpa alamat -> dipasangkan -> tersimpan dan dipakai lagi setelah restart -> gagal ganti -> dilepas."""
    from fake_vest import FakeBand

    async def until(cond, timeout=5):
        for _ in range(int(timeout / 0.02)):
            if cond():
                return
            await asyncio.sleep(0.02)
        raise AssertionError("waktu habis")

    async def run():
        sim = FakeBand(port=0, interval=0.02)
        sim.start()
        addr = f"tcp:127.0.0.1:{sim.port}"
        db = Database(tmp_path / "g.db", Config({}).tz)
        await db.init()

        async def scan(seconds):
            return [{"address": "AA:BB:CC:DD:EE:FF", "rssi": -80}, {"address": addr, "rssi": -40}]

        def make(cfg):
            state, bus = State(), Bus()
            bus.bind(asyncio.get_running_loop())
            b = BandClient(Config({"band": {"reconnect_s": 0.05, "pair_wait_s": 1, **cfg}}), state, bus, db, scan)
            return b, state, asyncio.create_task(b.run())

        async def stop(task):
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        b, state, task = make({})
        await asyncio.sleep(0.05)
        assert state.value("band", "enabled") is False and not task.done()       # menunggu dipasangkan, bukan berhenti
        assert [x["address"] for x in await b.search()] == [addr, "AA:BB:CC:DD:EE:FF"]
        r = await b.pair(addr)
        assert 70 < r["bpm"] < 90 and r["contact"]
        await until(lambda: state.value("band", "connected"))
        assert state.value("band", "enabled") is True
        with pytest.raises(PairError):
            await b.pair("tcp:127.0.0.1:1")                                      # gagal: band lama tetap dipakai
        await until(lambda: state.value("band", "connected"))
        assert b.address == addr
        await stop(task)
        b, state, task = make({"address": "tcp:127.0.0.1:1"})                    # restart: hasil pairing mengalahkan config
        await until(lambda: state.value("band", "connected"))
        await b.release()
        assert state.value("band", "enabled") is False and state.value("band", "connected") is False
        await stop(task)
        b, state, task = make({"address": addr})
        await asyncio.sleep(0.1)
        assert state.value("band", "enabled") is False                           # dilepas lewat aplikasi: config tidak menghidupkannya
        await stop(task)
        sim.stop()
        await db.close()
    asyncio.run(run())


def test_pair_again_when_vest_still_has_an_old_key():
    """Pasangan di band dihapus lewat BOOT, kunci di vest masih ada: dibuang lalu dipasangkan lagi. Band yang menolak tetap gagal."""
    from guardian.sensors.band import HR_UUID
    log = []

    class Client:
        stale, refuses = True, False

        async def connect(self): log.append("connect")
        async def disconnect(self): log.append("disconnect")

        async def pair(self):
            log.append("pair")
            if Client.stale or Client.refuses:
                raise RuntimeError("AuthenticationFailed")

        async def unpair(self):
            log.append("unpair")
            Client.stale = False

        async def start_notify(self, uuid, cb):
            assert uuid == HR_UUID
            cb(None, bytes([0x06, 78]))

    async def run():
        bus = Bus()
        bus.bind(asyncio.get_running_loop())
        b = BandClient(Config({"band": {"pair_wait_s": 1}}), State(), bus)

        async def make(_cb):
            return Client()
        b._make_client = make
        assert (await b.pair("AA:BB:CC:DD:EE:FF"))["bpm"] == 78
        assert log == ["connect", "pair", "unpair", "disconnect", "connect", "pair", "disconnect"]
        log.clear()
        Client.refuses = True
        with pytest.raises(PairError):
            await b.pair("AA:BB:CC:DD:EE:01")
        assert log.count("pair") == 2 and log.count("unpair") == 1 and b.address == "AA:BB:CC:DD:EE:FF"
    asyncio.run(run())


def test_band_api_only_for_admin_and_reports_reason(tmp_path):
    import bcrypt
    from starlette.testclient import TestClient

    from guardian.api.main import create_app
    from guardian.context import AppContext
    cfg = Config({"storage": {"db": str(tmp_path / "g.db")}}, tmp_path)
    (tmp_path / "web").mkdir()
    cfg.env.update(WEB_PASSWORD_HASH=bcrypt.hashpw(b"rahasia", bcrypt.gensalt(4)).decode(), SESSION_SECRET="uji")
    db = Database(tmp_path / "g.db", cfg.tz)
    ctx = AppContext(cfg=cfg, state=State(), bus=Bus(), db=db, snapshots=None)

    async def no_bluetooth(seconds):
        raise RuntimeError("No Bluetooth adapters found.")
    ctx.band = BandClient(cfg, ctx.state, ctx.bus, db, no_bluetooth)
    app = create_app(ctx)
    with TestClient(app) as c:
        c.portal.call(db.init)
        assert c.post("/api/band/search").status_code == 401
        c.post("/api/login", json={"password": "rahasia", "name": "A"})
        r = c.post("/api/band/search")
        assert r.status_code == 409 and "No Bluetooth" in r.json()["detail"]
        assert c.post("/api/band/pair", json={"address": "tcp:10.0.0.1:80"}).status_code == 422
        code = c.post("/api/devices/invite", json={"role": "monitor"}).json()["code"]
        m = TestClient(app)
        m.portal = c.portal
        m.post("/api/login", json={"password": code, "name": "B"})
        assert m.post("/api/band/search").status_code == 403 and m.delete("/api/band").status_code == 403
        c.portal.call(db.close)
