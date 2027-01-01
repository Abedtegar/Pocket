"""Buat ulang web/automation-default.json: isi editor Otomasi saat vest offline (katalog + template bawaan).

Jalankan dari sbc/ setelah mengubah blok, event, atau suara bawaan sebuah event: .venv/bin/python tools/make_automation_default.py
"""
import json
import sys
from pathlib import Path

SBC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SBC))
from guardian.automation import blocks  # noqa: E402

OUT = SBC / "web" / "automation-default.json"


def build() -> str:
    ws = blocks.default_workspace()
    sounds = [{"id": s, "label": s.removesuffix(".wav")} for s in sorted(blocks.sounds_in(ws))]
    data = {"enabled": False, "active": False, "is_default": True, "warnings": [], "errors": [],
            "workspace": ws, "catalog": blocks.catalog(sounds)}
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"


if __name__ == "__main__":
    OUT.write_text(build(), encoding="utf-8")
    print(OUT)
