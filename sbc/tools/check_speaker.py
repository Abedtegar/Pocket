"""Uji speaker tanpa menjalankan guardian: cek kartu, setel volume, putar suara, laporkan hasil.

    .venv/bin/python tools/check_speaker.py                 # test.wav, volume dari config.yaml
    .venv/bin/python tools/check_speaker.py --sound panic.wav --volume 70

Jika guardian sedang berjalan, pakai tombol "Uji speaker" di web (device bisa sedang dipakai -> 'busy').
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from guardian.config import load_config  # noqa: E402
from guardian.outputs.speaker import Speaker  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sound", default="test.wav")
    ap.add_argument("--volume", type=int, help="override speaker.volume_pct (0-100)")
    ap.add_argument("--device", help="override speaker.device")
    ap.add_argument("--card", help="override speaker.card")
    a = ap.parse_args()

    cfg = load_config()
    vol = a.volume if a.volume is not None else cfg.get("speaker.volume_pct")
    sp = Speaker(a.device or cfg.get("speaker.device", "default"), cfg.path(cfg.get("speaker.sounds_dir", "sounds")),
                 enabled=True, volume_pct=None if vol is None else int(vol),
                 mixer_control=cfg.get("speaker.mixer_control") or None, card=a.card or cfg.get("speaker.card") or None)
    sp.start()
    print(f"device : {sp.device} (kartu {sp.card or 'default'})")
    res = sp.self_test(a.sound)
    sp.stop()
    v = res.get("volume") or {}
    if v.get("volume_pct") is not None:
        print(f"volume : {v['volume_pct']}% (kontrol '{v['control']}')")
    elif v.get("error"):
        print(f"volume : GAGAL - {v['error']}")
    if res.get("ok"):
        print(f"putar  : OK - {res['sound']} selesai dalam {res['duration_s']} s. Pastikan suaranya terdengar.")
        return 0
    print(f"putar  : GAGAL - {res.get('error')}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
