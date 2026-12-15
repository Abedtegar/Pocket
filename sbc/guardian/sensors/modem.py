"""Sinyal 4G dari web admin modem "4G UFI" (POST /himiapi/json, wajib login).

Kredensial di .env: MODEM_USER (default admin) dan MODEM_PASSWORD. Password kosong -> modul tidak aktif.
Hanya membaca `getallstatus`; IMSI yang ikut dikirim modem sengaja tidak disimpan.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time

import httpx

log = logging.getLogger(__name__)

LOGIN_RETRY_S = 600   # login ditolak: jangan dicoba terus (hindari akun modem terkunci)


class ModemError(Exception):
    pass


class LoginRejected(ModemError):
    pass


def parse_dbm(value) -> int | None:
    """-95, "-95", "-95 dBm" -> -95. Di luar -120..-44 = tidak valid (aturan yang sama dengan web modem)."""
    m = re.search(r"-?\d+", str(value))
    v = int(m.group()) if m else None
    return v if v is not None and -120 <= v <= -44 else None


def bars(dbm: int | None) -> int:
    """0-4 batang; ambang sama dengan ikon sinyal di web modem."""
    if dbm is None:
        return 0
    return 4 if dbm >= -95 else 3 if dbm >= -102 else 2 if dbm >= -108 else 1 if dbm >= -115 else 0


class Modem:
    def __init__(self, client: httpx.AsyncClient, url: str, user: str, password: str):
        self.client = client
        self.api = url.rstrip("/") + "/himiapi/json"
        self.user, self.password = user, password
        self.session = ""

    async def _post(self, **body) -> dict:
        r = await self.client.post(self.api, json={**body, "sessionId": self.session},
                                   headers={"Authorization": self.session})
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, dict):
            raise ModemError("balasan modem tidak dikenal")
        return data

    async def _login(self) -> None:
        self.session = ""
        d = await self._post(cmdid="login", username=self.user, password=self.password)
        if d.get("reply") != "ok" or not d.get("session"):
            raise LoginRejected("login modem ditolak, cek MODEM_USER/MODEM_PASSWORD di .env")
        self.session = str(d["session"])

    async def read(self) -> dict:
        if not self.session:
            await self._login()
        d = await self._post(cmdid="getallstatus")
        if d.get("reply") == "SessionOut":
            await self._login()
            d = await self._post(cmdid="getallstatus")
        if d.get("reply") != "ok" or not isinstance(d.get("params"), dict):
            raise ModemError(f"modem membalas {d.get('reply')!r}")
        p = d["params"]
        dbm = parse_dbm(p.get("signalStrength"))
        return {"signal_dbm": dbm, "bars": bars(dbm), "carrier": p.get("carrier") or None,
                "lte_online": p.get("internetState") != "disconnected",
                "sim_ok": p.get("simCardState") != "invalid"}


async def run(cfg, state) -> None:
    n = cfg.get("network.modem", {}) or {}
    password = cfg.env.get("MODEM_PASSWORD", "")
    if not n.get("enabled", True):
        return
    if not password:
        log.info("sinyal modem nonaktif: MODEM_PASSWORD kosong di .env")
        return
    state.update("modem", configured=True)
    interval = float(n.get("interval_s", 10))
    last_err = None
    # trust_env=False: alamat lokal, jangan lewat proxy dari environment
    async with httpx.AsyncClient(timeout=6, trust_env=False) as client:
        modem = Modem(client, n.get("url", "http://192.168.100.1"), cfg.env.get("MODEM_USER") or "admin", password)
        while True:
            err, delay = None, interval
            try:
                state.update("modem", ok=True, error=None, ts=time.time(), **await modem.read())
            except Exception as e:
                err = str(e) if isinstance(e, ModemError) else f"modem tidak terjangkau ({type(e).__name__})"
                if isinstance(e, LoginRejected):
                    delay = LOGIN_RETRY_S
                state.update("modem", ok=False, error=err, signal_dbm=None, bars=0)
            if err != last_err:
                log.warning("sinyal modem: %s", err) if err else log.info("sinyal modem terbaca")
                last_err = err
            await asyncio.sleep(delay)
