"""Sinyal modem (himiapi), uji kecepatan, dan bentuk status `net`."""
import asyncio
import json

import httpx
import pytest
from starlette.testclient import TestClient

from guardian.config import Config
from guardian.context import AppContext
from guardian.sensors import speedtest
from guardian.sensors.modem import LoginRejected, Modem, bars, parse_dbm
from guardian.state import State


def _modem(handler, password="rahasia"):
    return Modem(httpx.AsyncClient(transport=httpx.MockTransport(handler)), "http://m/", "admin", password)


class FakeModem:
    def __init__(self):
        self.valid, self.logins = None, 0

    def __call__(self, req):
        b = json.loads(req.content)
        if b["cmdid"] == "login":
            self.logins += 1
            if b["password"] != "rahasia":
                return httpx.Response(200, json={"reply": "error"})
            self.valid = f"s{self.logins}"
            return httpx.Response(200, json={"reply": "ok", "session": self.valid})
        if b["sessionId"] != self.valid or req.headers["authorization"] != self.valid:
            return httpx.Response(200, json={"reply": "SessionOut"})
        return httpx.Response(200, json={"reply": "ok", "params": {
            "simCardState": "valid", "imsi": "5101234", "carrier": "Telkomsel",
            "internetState": "connected", "signalStrength": "-97"}})


def test_parse_dbm_and_bars():
    assert parse_dbm("-97 dBm") == -97 and parse_dbm(-1) is None and parse_dbm("") is None and parse_dbm(None) is None
    assert [bars(x) for x in (-95, -96, -103, -109, -116, None)] == [4, 3, 2, 1, 0, 0]


def test_modem_login_relogin_and_no_imsi():
    fake = FakeModem()

    async def main():
        m = _modem(fake)
        d = await m.read()
        assert d == {"signal_dbm": -97, "bars": 3, "carrier": "Telkomsel", "lte_online": True, "sim_ok": True}
        await m.read()
        assert fake.logins == 1             # sesi dipakai ulang
        fake.valid = "kedaluwarsa"
        assert (await m.read())["signal_dbm"] == -97
        assert fake.logins == 2
    asyncio.run(main())


def test_modem_wrong_password():
    with pytest.raises(LoginRejected):
        asyncio.run(_modem(FakeModem(), "salah").read())


def _app(tmp_path, monkeypatch, handler):
    from guardian.api.main import create_app
    cfg = Config({"storage": {"db": str(tmp_path / "g.db")}}, tmp_path)
    cfg.env["WEB_PASSWORD_HASH"] = ""
    (tmp_path / "web").mkdir(exist_ok=True)
    ctx = AppContext(cfg=cfg, state=State(), bus=None, db=None, snapshots=None)
    ctx.speedtest = speedtest.SpeedTest(cfg, ctx.state)
    real = httpx.AsyncClient
    monkeypatch.setattr(speedtest.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return create_app(ctx), ctx


def test_speedtest_endpoint_and_status(tmp_path, monkeypatch):
    async def down():
        for _ in range(4):
            yield bytes(50_000)

    def handler(req):
        return httpx.Response(200, content=down() if req.url.path == "/__down" else b"ok")
    app, ctx = _app(tmp_path, monkeypatch, handler)
    with TestClient(app) as c:
        n = c.get("/api/status").json()["net"]
        assert n["speed"]["down_mbps"] is None and n["modem"]["configured"] is False
        r = c.post("/api/net/speedtest")
        assert r.status_code == 200 and r.json()["down_mbps"] > 0 and r.json()["up_mbps"] > 0
        sp = c.get("/api/status").json()["net"]["speed"]
        assert sp["running"] is False and sp["age_s"] is not None
        ctx.speedtest.running = True
        assert c.post("/api/net/speedtest").status_code == 409


def test_speedtest_failure_clears_running(tmp_path, monkeypatch):
    app, ctx = _app(tmp_path, monkeypatch, lambda req: httpx.Response(429))
    with TestClient(app) as c:
        assert c.post("/api/net/speedtest").status_code == 503      # 502 dibaca aplikasi sebagai "vest offline"
        sp = c.get("/api/status").json()["net"]["speed"]
        assert sp["running"] is False and sp["error"] and ctx.speedtest.running is False
