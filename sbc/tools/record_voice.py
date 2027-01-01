"""Merekam contoh suara untuk melatih pengenal kata "tolong", lewat mikrofon vest yang sebenarnya.

    .venv/bin/python tools/record_voice.py --orang budi

Guardian harus sedang berjalan (suara diambil dari "dengar langsung"). Ulangi untuk tiap orang, ±3 menit per orang, lalu salin
folder model/suara/rekaman/ ke laptop dan jalankan model/suara/train_tolong.py. Minta izin dulu (untuk anak: izin orang tua),
pakai nama samaran, dan jangan memasukkan rekaman ke git.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import random
import re
import sys
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[2] / "model/suara/rekaman"
SECONDS = 2.5
PROMPTS = (
    [("tolong", "TERIAKKAN:  TOLONG!")] * 14 + [("tolong", "panggil agak keras:  tolong")] * 4
    + [("teriak", "TERIAK tanpa kata:  AAAAA!")] * 5
    + [("lain", f"panggil dengan keras:  {w}") for w in
       ("kosong", "potong", "dorong", "bolong", "tolak", "ayo", "halo", "bola", "sini", "tunggu", "ayah", "lari", "awas")]
)


def login(base: str, password: str) -> str:
    req = urllib.request.Request(base + "/api/login", json.dumps({"password": password}).encode(),
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return (r.headers.get("Set-Cookie") or "").split(";")[0]
    except urllib.error.HTTPError as e:
        sys.exit("Password salah" if e.code in (401, 403) else f"Login gagal: HTTP {e.code}")
    except OSError as e:
        sys.exit(f"Guardian tidak menjawab di {base} ({e}). Pastikan sedang berjalan.")


async def record(a, cookie: str) -> None:
    import websockets
    folder, saved = a.out / a.orang, 0
    prompts = random.sample(PROMPTS, len(PROMPTS))[:a.jumlah]
    async with websockets.connect(a.url.replace("http", "ws", 1) + "/ws/listen", additional_headers={"Cookie": cookie}) as ws:
        info = json.loads(await ws.recv())
        if info.get("codec") != "pcm":
            sys.exit("Jalankan di Orange Pi atau di jaringan hotspot; lewat internet mutunya diturunkan.")
        rate, buf, done = info["rate"], bytearray(), False

        async def pump():
            nonlocal done
            async for m in ws:
                if isinstance(m, bytes):
                    buf.extend(m)
            done = True
        task = asyncio.create_task(pump())
        await asyncio.sleep(a.jeda + 1)                          # bunyi pembuka vest
        for i, (label, text) in enumerate(prompts, 1):
            print(f"\n[{i}/{len(prompts)}]  {text}\n   siap…", end="", flush=True)
            await asyncio.sleep(a.jeda)
            print("  SEKARANG", flush=True)
            start = len(buf)
            await asyncio.sleep(SECONDS)
            if done:
                break
            pcm = bytes(buf[start:start + int(SECONDS * rate) * 2])
            peak = float(np.abs(np.frombuffer(pcm, np.int16)).max() / 32768) if pcm else 0.0
            if peak < 0.03:
                print("   terlalu pelan, tidak disimpan")
                continue
            path = folder / label / f"{time.strftime('%H%M%S')}_{i:02d}.wav"
            path.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(pcm)
            saved += 1
            print(f"   tersimpan (puncak {peak:.0%})" + ("  TERPOTONG, mundur sedikit" if peak > 0.99 else ""))
        task.cancel()
    print(f"\nSelesai: {saved} rekaman di {folder}" + ("  (sesi dengar langsung terputus, jalankan lagi)" if done else ""))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--orang", required=True, help="nama samaran, mis. anak07")
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--jumlah", type=int, default=len(PROMPTS))
    ap.add_argument("--jeda", type=float, default=1.5)
    a = ap.parse_args()
    if not re.fullmatch(r"[\w-]{1,30}", a.orang):
        sys.exit("--orang hanya huruf, angka, - dan _")
    asyncio.run(record(a, login(a.url, getpass.getpass("Password dashboard: ") if sys.stdin.isatty() else sys.stdin.readline().strip())))


if __name__ == "__main__":
    main()
