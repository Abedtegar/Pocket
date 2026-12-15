"""Uji kecepatan internet (unduh + unggah) ke speed.cloudflare.com. Memakai kuota modem tiap kali jalan.

Penghitung byte wlan0 tidak dipakai: isinya tercampur stream video kacamata di Wi-Fi lokal.
"""
from __future__ import annotations

import asyncio
import logging
import time

import httpx

log = logging.getLogger(__name__)

URL = "https://speed.cloudflare.com"
CHUNK = 16 * 1024


def mbps(n_bytes: int, seconds: float) -> float:
    return round(n_bytes * 8 / 1e6 / max(seconds, 1e-3), 2)


class SpeedTest:
    def __init__(self, cfg, state):
        self.cfg, self.state = cfg, state
        self.running = False

    async def _down(self, client: httpx.AsyncClient, n: int, max_s: float) -> float:
        got, first, t0 = 0, 0, None
        async with client.stream("GET", f"{URL}/__down", params={"bytes": n}) as r:
            r.raise_for_status()
            async for part in r.aiter_raw():
                now = time.monotonic()
                got += len(part)
                if t0 is None:      # hitung sejak data pertama: tanpa waktu handshake
                    t0, first = now, len(part)
                elif now - t0 > max_s:
                    break
        if t0 is None or got <= first:
            raise RuntimeError("tidak ada data unduhan")
        return mbps(got - first, now - t0)

    async def _up(self, client: httpx.AsyncClient, n: int, max_s: float) -> float:
        sent, t0 = 0, time.monotonic()

        async def body():
            nonlocal sent
            while sent < n and time.monotonic() - t0 < max_s:
                sent += CHUNK
                yield bytes(CHUNK)
        r = await client.post(f"{URL}/__up", content=body(), headers={"Content-Type": "application/octet-stream"})
        r.raise_for_status()
        return mbps(sent, time.monotonic() - t0)

    async def run(self) -> dict:
        if self.running:
            raise RuntimeError("uji kecepatan sedang berjalan")
        self.running = True
        self.state.update("speed", running=True, error=None)
        s = self.cfg.get("network.speedtest", {}) or {}
        max_s = float(s.get("max_s", 8))

        async def measure():
            async with httpx.AsyncClient(timeout=max_s) as client:
                down = await self._down(client, int(float(s.get("down_mb", 3)) * 1e6), max_s)
                up = await self._up(client, int(float(s.get("up_mb", 1)) * 1e6), max_s)
                return {"down_mbps": down, "up_mbps": up}
        try:
            res = await asyncio.wait_for(measure(), max_s * 5)
            self.state.update("speed", ts=time.time(), **res)
            log.info("uji kecepatan: unduh %(down_mbps)s Mbps, unggah %(up_mbps)s Mbps", res)
            return res
        except Exception as e:
            log.warning("uji kecepatan gagal: %r", e)
            self.state.update("speed", error="uji kecepatan gagal, koneksi terlalu lambat atau putus")
            raise
        finally:
            self.running = False
            self.state.update("speed", running=False)

    async def periodic(self) -> None:
        while True:
            every = float(self.cfg.get("network.speedtest.interval_min", 0) or 0)
            if every <= 0:
                return
            await asyncio.sleep(every * 60)
            try:
                await self.run()
            except Exception:
                pass  # sudah dicatat di run()
