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
from guardian.outputs.bt_audio import BtAudio  # noqa: E402
from guardian.outputs.speaker import Speaker  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sound", default="test.wav")
    ap.add_argument("--volume", type=int, help="override speaker.volume_pct (0-100)")
    ap.add_argument("--device", help="override speaker.device")
    ap.add_argument("--bt", help="MAC amplifier Bluetooth (override speaker.bluetooth.mac; 'none' = tanpa BT)")
    a = ap.parse_args()

    cfg = load_config()
    mac = a.bt or cfg.get("speaker.bluetooth.mac")
    bt = BtAudio(mac) if mac and str(mac).lower() != "none" else None
    vol = a.volume if a.volume is not None else cfg.get("speaker.volume_pct")
    sp = Speaker(a.device or cfg.get("speaker.device", "default"), cfg.path(cfg.get("speaker.sounds_dir", "sounds")),
                 enabled=True, volume_pct=None if vol is None else int(vol),
                 mixer_control=cfg.get("speaker.mixer_control") or None, bt=bt)
    sp.start()
    print(f"device : {sp.device} (kartu {sp.card or 'default'})")
    res = sp.self_test(a.sound)
    sp.stop()
    b = res.get("bluetooth")
    if b:
        print(f"bt     : {'OK' if b['ok'] else 'GAGAL'} - {b['mac']} connected={b['connected']} sink={b['sink']}"
              f" default={b['default_sink']}" + (f" ({b['error']})" if b.get("error") else ""))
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
