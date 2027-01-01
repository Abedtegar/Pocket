"""Band BLE: parser format standar dan alur sambung/putus lewat simulator."""
import asyncio
import struct
import sys
from pathlib import Path

import pytest

from guardian.bus import Bus
from guardian.config import Config
from guardian.sensors.band import BandClient, parse_diag, parse_hr
from guardian.state import State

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


def test_no_address_means_no_connection():
    async def run():
        await asyncio.wait_for(BandClient(Config({"band": {"address": None}}), State(), Bus()).run(), 1)
    asyncio.run(run())
