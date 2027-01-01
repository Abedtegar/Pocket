"""Cari dan pasangkan band detak jantung (sekali saja, di Orange Pi).

    sudo systemctl stop guardian
    .venv/bin/python tools/pair_band.py            # daftar band di sekitar
    .venv/bin/python tools/pair_band.py AA:BB:...  # pairing, lalu baca detak 10 detik

Band hanya menerima pairing bila belum punya pasangan; cara menghapusnya ada di `band esp32c3/README.md`.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bleak import BleakClient, BleakScanner  # noqa: E402

from guardian.sensors.band import HR_UUID, NAME, parse_hr  # noqa: E402


async def main() -> int:
    if len(sys.argv) < 2:
        print("mencari 10 detik…")
        found = await BleakScanner.discover(timeout=10, return_adv=True)
        bands = [(d, a) for d, a in found.values() if (a.local_name or d.name) == NAME]
        for d, a in bands:
            print(f"{d.address}  sinyal {a.rssi} dBm")
        print("Jalankan lagi dengan alamat band Anda." if bands else f"tidak ada '{NAME}'. Nyalakan band dan dekatkan.")
        return 0 if bands else 1
    dev = await BleakScanner.find_device_by_address(sys.argv[1], timeout=15)
    if dev is None:
        print("band tidak ditemukan")
        return 1
    async with BleakClient(dev) as c:
        await c.pair()
        print("pairing berhasil, membaca detak…")
        await c.start_notify(HR_UUID, lambda _c, d: print("bpm %d, menempel %s" % parse_hr(bytes(d))))
        await asyncio.sleep(10)
    print(f'Isi di config.yaml:\nband:\n  address: "{dev.address}"')
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
