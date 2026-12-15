"""Cek koneksi internet (modem 4G) dengan koneksi TCP ringan."""
from __future__ import annotations

import asyncio
import logging
import time

log = logging.getLogger(__name__)


async def check_once(host: str, port: int, timeout: float = 3.0) -> float | None:
    """Waktu connect TCP (≈ ping) dalam ms; None = tidak terjangkau."""
    t0 = time.monotonic()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
        ms = (time.monotonic() - t0) * 1000
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return round(ms, 1)
    except Exception:
        return None


async def run(cfg, state, bus) -> None:
    last = None
    while True:
        n = cfg.section("network")
        ms = await check_once(n.get("check_host", "1.1.1.1"), int(n.get("check_port", 53)))
        ok = ms is not None
        state.update("net", internet=ok, latency_ms=ms, checked=asyncio.get_running_loop().time())
        if ok != last:
            log.info("internet %s", "tersedia" if ok else "PUTUS")
            bus.publish("internet", ok)
            last = ok
        await asyncio.sleep(float(n.get("check_interval_s", 20)))
