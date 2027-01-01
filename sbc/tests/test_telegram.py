"""Antrean Telegram: yang ditolak tidak menahan yang lain, dan alarm tetap sampai walau fotonya ditolak."""
import asyncio

import pytest

from guardian.config import Config
from guardian.outputs import telegram as tg
from guardian.outputs.telegram import Telegram
from guardian.storage.db import Database
from guardian.storage.snapshots import SnapshotStore


class Reply:
    def __init__(self, code=200, why=""):
        self.body = {"ok": code == 200, "error_code": code, "description": why}

    def json(self):
        return self.body


class Server:
    """Pengganti api.telegram.org."""
    def __init__(self):
        self.sent, self.rule = [], lambda method, data: Reply()

    async def post(self, url, data=None, files=None):
        method = url.rsplit("/", 1)[1]
        r = self.rule(method, data)
        if isinstance(r, Exception):
            raise r
        if r.body["ok"]:
            self.sent.append((method, data.get("text") or data.get("caption") or ""))
        return r


@pytest.fixture
def run(tmp_path):
    def go(main):
        async def wrap():
            cfg = Config({"telegram": {"retry_interval_s": 0.01}}, tmp_path)
            cfg.env.update(TELEGRAM_TOKEN="t", TELEGRAM_CHAT_ID="1")
            db = Database(tmp_path / "g.db", cfg.tz)
            await db.init()
            t = Telegram(cfg, db, SnapshotStore(tmp_path / "foto"))
            await t.client.aclose()
            t.client = Server()
            try:
                await main(t, db, tmp_path)
            finally:
                await db.close()
        asyncio.run(wrap())
    return go


def ev(type_="panic", **kw):
    return {"id": type_, "ts": "2027-01-01T10:00:00+07:00", "type": type_, "severity": 3, "data": {}, "lat": -7.2, "lon": 112.7,
            "loc_src": "gps", **kw}


def test_rejected_photo_still_sends_text(run):
    async def main(t, db, tmp):
        (tmp / "foto").mkdir(exist_ok=True)
        (tmp / "foto" / "x.jpg").write_bytes(b"")
        t.client.rule = lambda m, d: Reply(400, "Bad Request: file must be non-empty") if m == "sendPhoto" else Reply()
        assert await t.notify(ev(snapshot="snapshots/x.jpg"))
        assert [m for m, _ in t.client.sent] == ["sendMessage", "sendLocation"] and "PANIC" in t.client.sent[0][1]
    run(main)


def test_rejected_message_does_not_block_queue(run, monkeypatch):
    monkeypatch.setattr(tg, "MAX_REJECT", 3)

    async def main(t, db, tmp):
        await db.outbox_add("x", {"text": "  "})
        await db.outbox_add("x", {"event": ev("help_call")})
        t.client.rule = lambda m, d: Reply(400, "message text is empty") if not (d.get("text") or "x").strip() else Reply()
        await t.drain()
        assert any("sendMessage" == m for m, _ in t.client.sent) and await db.outbox_count() == 1
        await t.drain()
        await t.drain()
        assert await db.outbox_count() == 0                     # terus ditolak: dibuang, tercatat di log
    run(main)


def test_network_and_config_errors_keep_everything(run):
    async def main(t, db, tmp):
        for reply in (OSError("putus"), Reply(400, "Bad Request: chat not found"), Reply(403, "bot was kicked"), Reply(429, "tunggu")):
            t.client.rule = lambda m, d, r=reply: r
            await db.outbox_add("x", {"text": "halo"})
            await t.drain()
        assert await db.outbox_count() == 4 and {r["tries"] for r in await db.outbox_list()} == {0}
    run(main)


def test_worker_survives_database_error(run):
    async def main(t, db, tmp):
        await db.outbox_add("x", {"text": "halo"})
        real, fails = db.outbox_delete, [1]

        async def flaky(row):
            if fails:
                fails.pop()
                raise OSError("disk penuh")
            await real(row)
        db.outbox_delete = flaky
        w = asyncio.create_task(t.outbox_worker())
        for _ in range(200):
            await asyncio.sleep(0.01)
            if await db.outbox_count() == 0:
                break
        assert not w.done() and await db.outbox_count() == 0
        w.cancel()
    run(main)
