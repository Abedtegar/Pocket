"""Klien band detak jantung lewat BLE (docs/SMART_VEST.md bagian 4).

Format HARUS cocok dengan `band esp32c3/src/main.cpp`. Hanya `band.address` yang disambung; pairing dilakukan
sekali dengan `tools/pair_band.py`. Alamat `tcp:host:port` = simulator (`tools/fake_vest.py`).
"""
from __future__ import annotations

import asyncio
import logging
import time

log = logging.getLogger(__name__)

NAME = "GUIDEO-Band"
HR_UUID = "00002a37-0000-1000-8000-00805f9b34fb"
BATT_UUID = "00002a19-0000-1000-8000-00805f9b34fb"
FW_UUID = "00002a26-0000-1000-8000-00805f9b34fb"
DIAG_UUID = "6e1d0002-5d1c-4f0a-9a53-47554944454f"
SILENT_S = 10.0      # tersambung tapi tanpa data selama ini -> sambung ulang


def parse_hr(data: bytes) -> tuple[int, bool]:
    """Heart Rate Measurement (0x2A37) -> (bpm, sensor menempel). Tidak menempel -> bpm 0."""
    if len(data) < 2:
        raise ValueError("paket detak terlalu pendek")
    flags = data[0]
    if flags & 0x01:
        if len(data) < 3:
            raise ValueError("paket detak 16-bit terlalu pendek")
        bpm = int.from_bytes(data[1:3], "little")
    else:
        bpm = data[1]
    contact = bool(flags & 0x02) if flags & 0x04 else bpm > 0
    return (bpm if contact else 0), contact


def parse_diag(data: bytes) -> tuple[int, int | None]:
    """Diagnostik -> (ir, RSSI dBm | None). Isi: ir u32 little-endian + rssi i8 (0 = tidak diketahui)."""
    if len(data) < 4:
        raise ValueError("paket diagnostik terlalu pendek")
    rssi = int.from_bytes(data[4:5], "little", signed=True) if len(data) > 4 else 0
    return int.from_bytes(data[:4], "little"), rssi or None


class SimClient:
    """Pengganti BleakClient untuk simulator: baris '<uuid> <hex>' lewat TCP, parser asli tetap dipakai."""

    def __init__(self, address: str, disconnected_callback=None):
        _, self.host, port = address.split(":")
        self.port = int(port)
        self._cb = disconnected_callback
        self._notify: dict[str, object] = {}
        self._task: asyncio.Task | None = None
        self._writer = None

    async def connect(self) -> None:
        reader, self._writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 5)
        self._task = asyncio.create_task(self._read(reader))

    async def _read(self, reader) -> None:
        try:
            while line := await reader.readline():
                uuid, hexdata = line.decode().split()
                if uuid in self._notify:
                    self._notify[uuid](None, bytearray.fromhex(hexdata))
        finally:
            if self._cb:
                self._cb(self)

    async def start_notify(self, uuid, cb) -> None:
        self._notify[uuid] = cb

    async def read_gatt_char(self, uuid) -> bytes:
        return {FW_UUID: b"simulator"}[uuid]

    async def disconnect(self) -> None:
        if self._writer:
            self._writer.close()
        if self._task:
            self._task.cancel()


class BandClient:
    def __init__(self, cfg, state, bus):
        self.cfg = cfg
        self.state = state
        self.bus = bus
        self.address = str(cfg.get("band.address") or "").strip()
        self._last_data = 0.0

    async def run(self) -> None:
        if not self.address:
            log.warning("band.address kosong -> band tidak disambung (jalankan tools/pair_band.py)")
            return
        last_err = None
        while True:
            try:
                await self._session()
                last_err = None
            except asyncio.CancelledError:
                raise
            except Exception as e:
                msg = f"{type(e).__name__}: {e}"
                if msg != last_err:  # band di luar jangkauan: cukup dicatat sekali
                    log.warning("band: %s", msg)
                    last_err = msg
            finally:
                self.state.update("band", connected=False, rssi=None)
            await asyncio.sleep(float(self.cfg.get("band.reconnect_s", 5)))

    async def _make_client(self, on_disconnect):
        if self.address.startswith("tcp:"):
            return SimClient(self.address, on_disconnect)
        from bleak import BleakClient, BleakScanner
        dev = await BleakScanner.find_device_by_address(self.address, timeout=10)
        if dev is None:
            raise ConnectionError(f"band {self.address} tidak ditemukan (mati / di luar jangkauan)")
        return BleakClient(dev, disconnected_callback=on_disconnect)

    async def _session(self) -> None:
        gone = asyncio.Event()
        client = await self._make_client(lambda _c: gone.set())
        try:
            await client.connect()
            # band baru mengirim data setelah sambungan terenkripsi; belum pairing -> tidak ada data / diputus band
            await client.start_notify(HR_UUID, self._on_hr)
            self._last_data = time.monotonic()
            self.state.update("band", connected=True)
            log.info("band tersambung: %s", self.address)
            for uuid, cb in ((DIAG_UUID, self._on_diag), (BATT_UUID, self._on_batt)):
                try:
                    await client.start_notify(uuid, cb)
                except Exception as e:  # opsional
                    log.info("band tanpa karakteristik %s: %s", uuid[:8], e)
            try:
                fw = bytes(await client.read_gatt_char(FW_UUID)).decode(errors="replace")
                self.state.update("band", fw=fw)
            except Exception as e:
                log.debug("versi firmware band tidak terbaca: %s", e)
            while not gone.is_set():
                try:
                    await asyncio.wait_for(gone.wait(), 1)
                except asyncio.TimeoutError:
                    if time.monotonic() - self._last_data > SILENT_S:
                        raise ConnectionError(f"band tidak mengirim data selama {SILENT_S:.0f} s")
            log.warning("band terputus")
        finally:
            try:
                await client.disconnect()
            except Exception as e:
                log.debug("putus band: %s", e)

    # ---- notifikasi (berjalan di event loop) ----
    def _on_hr(self, _char, data) -> None:
        try:
            bpm, finger = parse_hr(bytes(data))
        except ValueError as e:
            log.warning("band: %s", e)
            return
        now = time.time()
        self._last_data = time.monotonic()
        self.state.update("hr", bpm=bpm, finger=finger, ts=now)
        self.state.update("band", last_data=now)
        self.state.update("raw", band_hr={"hex": bytes(data).hex(), "ts": now})
        self.bus.publish("hr", {"bpm": bpm, "finger": finger, "ts": now})

    def _on_diag(self, _char, data) -> None:
        try:
            ir, rssi = parse_diag(bytes(data))
        except ValueError as e:
            log.warning("band: %s", e)
            return
        self.state.update("hr", ir=ir)
        self.state.update("band", rssi=rssi)

    def _on_batt(self, _char, data) -> None:
        if data and data[0] <= 100:
            self.state.update("band", batt_pct=int(data[0]))
