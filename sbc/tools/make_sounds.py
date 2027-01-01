"""Buat WAV placeholder untuk tiap event di sounds/ (ganti dengan rekaman suara arahan, lihat K7).

    python tools/make_sounds.py              # yang belum ada saja, rekaman Anda tidak ditimpa
    python tools/make_sounds.py ready.wav    # buat ulang file tertentu (menimpa!)
"""
from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

RATE = 22050
OUT = Path(__file__).resolve().parent.parent / "sounds"


def tone(freq: float, dur: float, vol: float = 0.6) -> list[float]:
    n = int(RATE * dur)
    fade = int(RATE * 0.01)
    out = []
    for i in range(n):
        env = min(1.0, i / fade, (n - i) / fade)
        out.append(vol * env * math.sin(2 * math.pi * freq * i / RATE))
    return out


def silence(dur: float) -> list[float]:
    return [0.0] * int(RATE * dur)


def sweep(f0: float, f1: float, dur: float, vol: float = 0.6) -> list[float]:
    n = int(RATE * dur)
    out, phase = [], 0.0
    for i in range(n):
        f = f0 + (f1 - f0) * i / n
        phase += 2 * math.pi * f / RATE
        out.append(vol * math.sin(phase))
    return out


def bell(freq: float, dur: float, vol: float = 0.5) -> list[float]:
    """Nada lonceng: fundamental + harmonik, serangan cepat, peluruhan eksponensial."""
    n = int(RATE * dur)
    out = []
    for i in range(n):
        t = i / RATE
        env = min(1.0, i / (RATE * 0.005)) * math.exp(-4.0 * t / dur)
        s = (math.sin(2 * math.pi * freq * t) + 0.4 * math.sin(2 * math.pi * 2 * freq * t)
             + 0.15 * math.sin(2 * math.pi * 3 * freq * t))
        out.append(vol * env * s / 1.55)
    return out


def mix_at(base: list[float], add: list[float], start_s: float) -> list[float]:
    i0 = int(RATE * start_s)
    out = base + [0.0] * max(0, i0 + len(add) - len(base))
    for i, x in enumerate(add):
        out[i0 + i] += x
    return out


def ready_chime() -> list[float]:
    """Arpeggio naik C5-E5-G5-C6 yang saling tumpang (nada 'sistem siap')."""
    out: list[float] = []
    for k, f in enumerate((523.25, 659.25, 783.99, 1046.5)):
        out = mix_at(out, bell(f, 1.2 if k == 3 else 0.6, 0.55), 0.16 * k)
    return out


ONLY: set[str] = set()


def write(name: str, samples: list[float]) -> None:
    if name not in ONLY if ONLY else (OUT / name).exists():
        return
    OUT.mkdir(exist_ok=True)
    with wave.open(str(OUT / name), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, s)) * 32767)) for s in samples))
    print("dibuat", OUT / name)


def main() -> None:
    write("panic.wav", sum((sweep(600, 1200, 0.4) + sweep(1200, 600, 0.4) for _ in range(4)), []))
    write("weapon.wav", sum((tone(1000, 0.18) + silence(0.08) for _ in range(5)), []))
    write("hr.wav", sum((tone(700, 0.25) + silence(0.15) for _ in range(2)), []))
    write("zone.wav", tone(600, 0.7))
    write("offline.wav", tone(880, 0.25) + tone(660, 0.25) + tone(440, 0.4))
    write("battery.wav", tone(400, 0.15) + silence(0.1) + tone(400, 0.15))
    write("test.wav", tone(880, 0.3))
    write("ready.wav", ready_chime())
    write("listen.wav", bell(880, 0.25) + bell(1175, 0.4))  # orang tua mulai mendengarkan


if __name__ == "__main__":
    import sys
    ONLY.update(sys.argv[1:])
    main()
