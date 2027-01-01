"""HTTPS lokal di hotspot + batas kecepatan CPU."""
import asyncio
import shutil
import socket
import ssl
import subprocess

import pytest

from guardian import sysinfo
from guardian.api import tls
from guardian.config import Config


def _cert(d, cn):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                    "-days", "2", "-subj", f"/CN={cn}", "-keyout", d / "key.pem", "-out", d / "cert.pem"],
                   check=True, capture_output=True)


async def _app(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"2")]})
    await send({"type": "http.response.body", "body": scope["scheme"][:2].encode()})


@pytest.mark.skipif(not shutil.which("openssl"), reason="butuh openssl")
def test_https_waits_for_cert_and_reloads_renewal(tmp_path, monkeypatch):
    monkeypatch.setattr(tls, "CHECK_S", 0.05)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cfg = Config({"api": {"https": {"host": "127.0.0.1", "port": port, "cert": "cert.pem", "key": "key.pem"}}}, tmp_path)

    def peer():
        ctx = ssl._create_unverified_context()
        with socket.create_connection(("127.0.0.1", port), 2) as raw, ctx.wrap_socket(raw) as t:
            der = t.getpeercert(True)
            t.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            data = b""
            while chunk := t.recv(4096):
                data += chunk
        return der, data

    async def until(fn):
        for _ in range(100):
            try:
                if (r := await asyncio.to_thread(fn)):
                    return r
            except OSError:
                pass
            await asyncio.sleep(0.05)
        raise AssertionError("waktu habis")

    async def scenario():
        task = asyncio.create_task(tls.run(cfg, _app))
        await asyncio.sleep(0.2)
        assert not task.done()                          # belum ada sertifikat: menunggu, tidak gagal
        _cert(tmp_path, "satu")
        der, data = await until(peer)
        assert data.startswith(b"HTTP/1.1 200") and data.endswith(b"ht")
        _cert(tmp_path, "dua")
        assert await until(lambda: peer()[0] != der)    # sertifikat baru dipakai tanpa restart
        (tmp_path / "cert.pem").write_text("rusak")
        await asyncio.sleep(0.2)
        assert (await asyncio.to_thread(peer))[1].startswith(b"HTTP/1.1 200")
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        with pytest.raises(OSError):
            await asyncio.to_thread(peer)

    asyncio.run(scenario())


def test_bind_before_hotspot_ip_exists():
    try:
        s = tls._bind("192.168.60.1", 0)
    except PermissionError:
        pytest.skip("tidak diizinkan di lingkungan ini")
    s.close()


@pytest.mark.parametrize("limit,expect", [(1200, 1200000), (1250, 1200000), (100, 480000), (None, 1512000)])
def test_cpu_limit_picks_available_frequency(tmp_path, monkeypatch, limit, expect):
    p = tmp_path / "policy0"
    p.mkdir()
    for name, val in {"cpuinfo_max_freq": "1512000", "scaling_max_freq": "1416000", "scaling_cur_freq": "1008000",
                      "scaling_available_frequencies": "480000 1008000 1200000 1512000 \n"}.items():
        (p / name).write_text(val)
    monkeypatch.setattr(sysinfo, "CPUFREQ", str(tmp_path))
    sysinfo.limit_cpu(limit)
    assert int((p / "scaling_max_freq").read_text()) == expect
    assert sysinfo.cpu_mhz() == 1008
