"""HP anak: token terbatas, bukti dekat, pemilihan lokasi, zona, tombol darurat, dan pemancar kode BLE."""
import asyncio
import shutil
import sqlite3
import subprocess
from pathlib import Path
import time

import bcrypt
import pytest
from starlette.testclient import TestClient

from guardian.api.tls import mark_local
from guardian.child import ChildLink
from guardian.config import Config
from guardian.context import AppContext
from guardian.emergency import Emergency
from guardian.engine.event_engine import EventEngine
from guardian.engine.rules import RuleRunner
from guardian.location import LocationPicker, choose
from guardian.state import State
from guardian.bus import Bus
from guardian.storage.db import Database

NOW = 1_800_000_000.0
CFG = Config({"gps": {"stale_s": 30}, "child": {"stale_s": 45, "max_acc_m": 100}})


def vest(age=1, **kw):
    return {"fix": True, "lat": 1.0, "lon": 1.0, "fix_ts": NOW - age, "sats": 7, "hdop": 1.1, **kw}


def phone(age=1, acc=10, near=True):
    return {"paired": True, "near": near, "lat": 2.0, "lon": 2.0, "acc_m": acc, "fix_ts": NOW - age}


@pytest.mark.parametrize("v,p,src", [
    (vest(), phone(), "phone"),
    (vest(), phone(near=False), "gps"),
    (vest(), phone(age=46), "gps"),
    (vest(), phone(acc=150), "gps"),
    (vest(age=31), phone(acc=150), "phone"),            # kasar, tetapi satu-satunya
    (vest(fix=False), phone(acc=None), "phone"),
    (vest(age=31), phone(near=False), None),
])
def test_choose(v, p, src):
    got = choose(v, p, NOW, CFG)
    assert (got and got["src"]) == src


def test_lost_sources_keep_last_position():
    st = State()
    pick = LocationPicker(CFG, st)
    st.update("gps_vest", **vest())
    pick.update(NOW)
    st.update("child", **phone())
    pick.update(NOW)
    assert st.get("gps")["src"] == "phone" and st.get("gps")["acc_m"] == 10
    pick.update(NOW + 100)
    g = st.get("gps")
    assert (g["fix"], g["lat"], g["fix_ts"]) == (False, 2.0, NOW - 1)


# ---------------- API ----------------
@pytest.fixture
def web(tmp_path):
    from guardian.api.main import create_app
    cfg = Config({"storage": {"db": str(tmp_path / "g.db")}, "child": {"near_s": 60}, "alerts": {"cooldown_s": {"panic": 10}}})
    cfg.env["WEB_PASSWORD_HASH"] = bcrypt.hashpw(b"rahasia", bcrypt.gensalt(4)).decode()
    cfg.env["SESSION_SECRET"] = "uji"
    state, bus = State(), Bus()
    db = Database(tmp_path / "g.db", cfg.tz)
    ctx = AppContext(cfg=cfg, state=state, bus=bus, db=db, snapshots=None)
    ctx.child = ChildLink(cfg, state, db)
    ctx.engine = EventEngine(cfg, state, bus, db, None, None, None, lambda: None)
    ctx.emergency = ctx.engine.emergency = Emergency(cfg, db, bus)
    bus.on("event", ctx.emergency.on_event)
    app = create_app(ctx)
    app.router.on_startup.append(db.init) if hasattr(app.router, "on_startup") else None
    with TestClient(app) as c:
        if db.conn is None:
            c.portal.call(db.init)
        c.ctx, c.app_ = ctx, app
        yield c
        c.portal.call(db.close)


def pair(c):
    r = c.post("/api/child/pair", json={"password": "rahasia", "name": "HP Uji"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_token_is_limited_and_revocable(web):
    assert web.post("/api/child/pair", json={"password": "salah"}).status_code == 403
    old = pair(web)
    saved = web.portal.call(web.ctx.db.get_setting, "child_phone")
    assert old["Authorization"].split()[1] not in str(saved) and saved["name"] == "HP Uji"
    assert web.get("/api/child/status", headers=old).status_code == 200
    for path in ("/api/status", "/api/events", "/api/settings", "/api/frame"):     # dashboard tetap tertutup
        assert web.get(path, headers=old).status_code == 401, path
    assert web.get("/api/child/status").status_code == 401
    new = pair(web)                                          # HP baru mencabut yang lama
    assert web.get("/api/child/status", headers=old).status_code == 401
    assert web.post("/api/child/unpair", headers=new, json={"password": "salah"}).status_code == 403
    assert web.delete("/api/child", headers=new).status_code == 401                # butuh login orang tua
    assert web.post("/api/child/unpair", headers=new, json={"password": "rahasia"}).status_code == 200
    assert web.get("/api/child/status", headers=new).status_code == 401
    assert not web.ctx.state.value("child", "paired")


def test_near_needs_valid_code_or_hotspot(web):
    h = pair(web)
    child, body = web.ctx.child, {"lat": -7.28, "lon": 112.79, "acc_m": 12, "age_s": 2, "battery": 64}

    def send(client=web, **kw):
        return client.post("/api/child/location", headers={**h, "X-Forwarded-For": "192.168.60.20"}, json={**body, **kw}).json()
    assert send(code="00" * 8)["near"] is False              # kode palsu + IP palsu
    assert web.ctx.state.value("child", "lat") is None       # lokasi HP yang jauh tidak disimpan
    codes = [child.new_code() for _ in range(4)]
    for c in codes:
        child.code_sent(c)
    assert send(code=codes[0].hex())["near"] is False        # sudah kedaluwarsa (3 kode terakhir saja)
    assert send(code=codes[1].hex().upper())["near"] is True
    assert web.ctx.state.value("child", "near") is False     # baru satu laporan
    assert send(code=codes[3].hex())["near_via"] == "ble" and web.ctx.state.value("child", "near")
    child.expire(time.monotonic() + 61)
    assert not web.ctx.state.value("child", "near")
    with TestClient(mark_local(web.app_)) as local:
        assert send(local)["near_via"] == "hotspot"
    assert web.post("/api/child/location", headers=h, json={**body, "lat": 91}).status_code == 422


def test_panic_from_far_phone_uses_phone_location(web):
    h = pair(web)
    web.ctx.state.update("gps", lat=1.0, lon=1.0, fix_ts=time.time(), src="gps")
    r = web.post("/api/child/panic", headers=h, json={"lat": -7.28, "lon": 112.79, "acc_m": 9.6, "age_s": 3}).json()
    ev = web.portal.call(web.ctx.db.get_event, r["id"])
    assert (ev["type"], ev["severity"], ev["lat"], ev["loc_src"]) == ("panic", 3, -7.28, "phone")
    assert ev["data"] == {"source": "phone", "near": False, "acc_m": 10, "loc_age_s": 3}
    assert web.post("/api/child/panic", headers=h, json={}).json()["id"] == r["id"]   # masih kejadian yang sama
    from guardian.outputs.telegram import format_message
    assert "Dari: HP anak" in format_message(ev, None) and "(HP anak, 3 dtk lalu)" in format_message(ev, None)
    assert web.post("/api/child/panic", json={}).status_code == 401


# ---------------- zona ----------------
def test_zone_ignores_source_switch_and_coarse_location(tmp_path):
    async def go():
        cfg = Config({"gps": {"stale_s": 30}, "child": {"max_acc_m": 100}})
        st, out = State(), []
        db = Database(tmp_path / "g.db", cfg.tz)
        await db.init()
        await db.add_zone("Sungai", 2.0, 2.0, 50)

        class Eng:
            async def emit(self, type_, data=None, **kw):
                out.append(type_)
        r = RuleRunner(cfg, st, Bus(), Eng(), db)
        await r.reload_zones()
        t0 = time.time()

        async def at(src, lat, fix, acc=None):
            st.update("gps", enabled=True, fix=True, src=src, lat=lat, lon=lat, fix_ts=t0 + fix / 1000, acc_m=acc)
            await r._tick()
            return out.count("zone_enter")
        assert await at("gps", 1.0, 1) == 0
        assert await at("phone", 2.0, 2, 10) == 0            # titik pertama setelah berganti sumber
        assert await at("phone", 2.0, 2, 10) == 0            # titik yang sama, bukan laporan baru
        assert await at("phone", 2.0, 3, 300) == 0           # terlalu kasar
        assert await at("phone", 2.0, 4, 10) == 1
        rows = await db.track_since(5)
        assert rows[0]["src"] == "gps"
        await db.close()
    asyncio.run(go())


# ---------------- database lama ----------------
def test_old_database_gets_new_columns(tmp_path):
    con = sqlite3.connect(tmp_path / "g.db")
    con.executescript("CREATE TABLE gps_track (ts TEXT, lat REAL, lon REAL, sats INTEGER, hdop REAL);"
                      "INSERT INTO gps_track VALUES ('2999-01-01', 1, 2, 3, 0.9);"
                      "CREATE TABLE events (id TEXT PRIMARY KEY, ts TEXT NOT NULL, type TEXT NOT NULL, severity INTEGER NOT NULL,"
                      " data TEXT, lat REAL, lon REAL, loc_src TEXT, snapshot TEXT, notified INTEGER DEFAULT 0,"
                      " acknowledged INTEGER DEFAULT 0);"
                      "INSERT INTO events (id, ts, type, severity) VALUES ('x', '2999', 'panic', 3);")
    con.commit()
    con.close()

    async def go():
        for _ in range(2):                                   # kedua kali: kolom sudah ada
            db = Database(tmp_path / "g.db", CFG.tz)
            await db.init()
            await db.set_event_audio("x", "audio/a.ogg")
            assert (await db.get_event("x"))["audio"] == "audio/a.ogg"
            row = (await db.track_since(1))[0]
            assert (row["lat"], row["src"], row["acc_m"]) == (1, None, None)
            await db.close()
    asyncio.run(go())


# ---------------- pemancar BLE lawan BlueZ tiruan di D-Bus sungguhan ----------------
@pytest.mark.skipif(not shutil.which("dbus-daemon"), reason="dbus-daemon tidak ada")
def test_beacon_registers_rotating_code_with_bluez(tmp_path):
    pytest.importorskip("dbus_fast")
    import beacon_bluez
    from guardian.sensors.beacon import COMPANY, MAGIC, Beacon
    daemon = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1"],
                              stdout=subprocess.PIPE, text=True)
    addr = daemon.stdout.readline().strip()

    async def go():
        cfg = Config({"child": {"code_s": 0.1}})
        st, db = State(), Database(tmp_path / "g.db", cfg.tz)
        await db.init()
        child = ChildLink(cfg, st, db)
        fake = await beacon_bluez.start(addr)
        task = asyncio.create_task(Beacon(cfg, st, child, addr).run())
        await asyncio.sleep(0.2)
        assert fake.seen == []                               # belum ada HP anak: tidak memancar
        await child.pair("HP")
        await asyncio.sleep(0.5)
        assert st.value("child", "beacon") == "ok" and len(fake.seen) >= 3 and len(fake.active) <= 1
        props = fake.seen[-1]
        assert props["Type"].value == "broadcast"
        sent = [bytes(p["ManufacturerData"].value[COMPANY].value) for p in fake.seen]
        assert all(s.startswith(MAGIC) and len(s) == len(MAGIC) + 8 for s in sent) and len(set(sent)) == len(sent)
        code = sent[-1][len(MAGIC):]
        assert child.report(code=code.hex(), local=False, lat=None, lon=None, acc_m=None, age_s=0, battery=None)
        await child.unpair()
        await asyncio.sleep(0.3)
        assert not fake.active and st.value("child", "beacon") is None
        fake.refuse = True
        await child.pair("HP")
        await asyncio.sleep(0.3)
        assert "penuh" in st.value("child", "beacon")
        task.cancel()
        await db.close()
    try:
        asyncio.run(asyncio.wait_for(go(), 20))
    finally:
        daemon.kill()
        daemon.wait()


def test_beacon_and_api_constants_match_android():
    import re
    from guardian.sensors.beacon import COMPANY, MAGIC
    kt = (Path(__file__).resolve().parents[2] / "android/core/src/main/kotlin/id/guideo/core/ChildClient.kt").read_text()
    assert int(re.search(r"COMPANY = (0x\w+)", kt)[1], 16) == COMPANY
    assert re.search(r'MAGIC = "(\w+)"', kt)[1].encode() == MAGIC
    from guardian.api.child import router
    ours = {r.path for r in router.routes}
    assert {"/api/child/" + p for p in re.findall(r'"/api/child/(\w+)"', kt)} <= ours
