"""HTTPS langsung di hotspot (docs/SMART_VEST.md bagian 6): alamat Tailscale yang sama, tanpa lewat internet.

HP di hotspot mendapat IP Orange Pi untuk nama Tailscale-nya (dnsmasq, deploy/setup_https.sh), lalu tersambung ke
sini dengan sertifikat resmi dari `tailscale cert`. Di luar hotspot nama yang sama tetap lewat Tailscale Funnel.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import socket

import uvicorn

log = logging.getLogger(__name__)

CHECK_S = 30.0
KEEP_ALIVE_S = 75      # HP anak melapor tiap 10-20 s: lebih pendek berarti jabat tangan TLS baru setiap laporan
IP_FREEBIND = getattr(socket, "IP_FREEBIND", 15)  # Linux: boleh bind walau IP hotspot belum muncul


def _bind(host: str, port: int) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.IPPROTO_IP, IP_FREEBIND, 1)
        s.bind((host, port))
    except OSError:
        s.close()
        raise
    s.setblocking(False)
    return s


def _stamp(cert, key):
    try:
        return cert.stat().st_mtime_ns, key.stat().st_mtime_ns
    except OSError:
        return None


def mark_local(app):
    """Tandai permintaan yang masuk lewat HTTPS hotspot (`scope["guideo_local"]`).

    Dipakai untuk memutuskan HP anak dekat vest. Alamat IP tidak bisa dipakai: port 8000 percaya X-Forwarded-For.
    """
    async def local(scope, receive, send):
        await app({**scope, "guideo_local": True}, receive, send)
    return local


async def run(cfg, app) -> None:
    """Menunggu sertifikat ada, melayani HTTPS, dan memuat ulang sertifikat yang diperpanjang tanpa restart."""
    cert, key = cfg.path(cfg.get("api.https.cert")), cfg.path(cfg.get("api.https.key"))
    host, port = cfg.get("api.https.host"), int(cfg.get("api.https.port", 443))
    if _stamp(cert, key) is None:
        log.info("HTTPS lokal menunggu sertifikat %s (deploy/setup_https.sh)", cert)
    last_error = ""
    while True:
        seen = _stamp(cert, key)
        if seen is not None:
            try:
                conf = uvicorn.Config(mark_local(app), log_level="warning", lifespan="off", timeout_keep_alive=KEEP_ALIVE_S,
                                      ssl_certfile=str(cert), ssl_keyfile=str(key))
                conf.load()
                sock = _bind(host, port)
                break
            except Exception as e:
                if str(e) != last_error:  # dicoba terus, tetapi dicatat sekali
                    last_error = str(e)
                    log.error("HTTPS lokal %s:%s gagal: %s", host, port, e)
        await asyncio.sleep(CHECK_S)

    server = uvicorn.Server(conf)
    server.install_signal_handlers = lambda: None
    server.capture_signals = contextlib.nullcontext  # sinyal ditangani server utama di __main__
    task = asyncio.create_task(server.serve(sockets=[sock]))
    log.info("HTTPS lokal aktif di %s:%s", host, port)
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=CHECK_S)
            now = _stamp(cert, key)
            if now and now != seen:
                seen = now
                try:
                    conf.ssl.load_cert_chain(str(cert), str(key))
                    log.info("sertifikat HTTPS diperbarui")
                except OSError as e:  # termasuk ssl.SSLError; sertifikat lama tetap dipakai
                    log.error("sertifikat HTTPS baru tidak bisa dimuat: %s", e)
    finally:
        server.should_exit = True
        with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
            await asyncio.wait_for(task, 3)
