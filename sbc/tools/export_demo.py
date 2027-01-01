"""Ekspor dashboard web jadi HTML mandiri (data simulasi) untuk desainer: ../export/guardian-dashboard-demo[.zip].

Jalankan dari sbc/: .venv/bin/python tools/export_demo.py [folder_output]
(folder_output untuk uji tampilan tanpa menimpa export/; isinya dihapus dulu, harus bernama guardian-dashboard-demo)
"""
import base64
import json
import re
import shutil
import sys
import wave
from pathlib import Path

import yaml

SBC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SBC))
from guardian.automation import blocks  # noqa: E402
from guardian.config import Config  # noqa: E402
from guardian.engine.event_engine import SEVERITY  # noqa: E402

WEB, DEMO = SBC / "web", SBC / "tools" / "demo"
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else SBC.parent / "export" / "guardian-dashboard-demo"
assert OUT.name == "guardian-dashboard-demo", "folder output harus bernama guardian-dashboard-demo"
FONT = "fonts/inter-latin.woff2"


def sounds():
    for p in sorted((SBC / "sounds").glob("*.wav")):
        with wave.open(str(p)) as w:
            yield {"id": p.name, "label": p.stem, "builtin": True, "size": p.stat().st_size,
                   "duration_s": round(w.getnframes() / w.getframerate(), 2)}


def sub(pat, rep, s):
    s, n = re.subn(pat, lambda _: rep, s)
    assert n, f"pola tidak ditemukan di index.html: {pat}"
    return s


cfg = Config(yaml.safe_load((SBC / "config.yaml").read_text(encoding="utf-8")))  # tanpa .env/DB: tak ada data pribadi
settings = cfg.editable_view()
data = {"severity": SEVERITY, "settings": settings, "sensor": cfg.get("camera.sensor"),
        "preprocess": cfg.get("camera.preprocess"), "workspace": blocks.default_workspace(),
        "catalog": blocks.catalog(), "sounds": list(sounds())}

html = (WEB / "index.html").read_text(encoding="utf-8")
html = sub(r'\s*<link rel="(manifest|apple-touch-icon)"[^>]*>', "", html)
# demo dibuka dari file, tanpa server: pustaka diambil dari internet
html = sub(r'/vendor/leaflet-([\d.]+)/', "https://unpkg.com/leaflet@1.9.4/dist/", html)
html = sub(r'/icons/icon\.svg', "icon.svg", html)
html = sub(r'/style\.css\?v=\d+', "style.css", html)
mock = '<script src="demo-data.js"></script>\n  <script src="demo-mock.js"></script>\n  '
html = sub(r'<script src="/app\.js\?v=\d+">', mock + '<script src="app.js">', html)
html = sub(r'/automation\.js\?v=\d+', "automation.js", html)
html = sub(r'/talk\.js\?v=\d+', "talk-demo.js", html)

files = {
    "index.html": html,
    "demo-data.js": "window.DEMO_DATA = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n",
    "style.css": (WEB / "style.css").read_text(encoding="utf-8"),
    "app.js": (WEB / "app.js").read_text(encoding="utf-8"),
    "automation.js": sub(r"/vendor/blockly-11\.2\.1", "https://unpkg.com/blockly@11.2.1",
                         (WEB / "automation.js").read_text(encoding="utf-8")),
    "icon.svg": (WEB / "icons" / "icon.svg").read_text(encoding="utf-8"),
    "demo-mock.js": (DEMO / "demo-mock.js").read_text(encoding="utf-8"),
    "talk-demo.js": (DEMO / "talk-demo.js").read_text(encoding="utf-8"),
}

# koordinat default peta = lokasi asli; samarkan
files["app.js"] = sub(r"\[-7\.28, 112\.79\]", "[-6.1754, 106.8272]", files["app.js"])

if OUT.exists():
    shutil.rmtree(OUT)
(OUT / "sumber").mkdir(parents=True)
for name, text in files.items():
    (OUT / "sumber" / name).write_text(text, encoding="utf-8")
shutil.copytree(WEB / "fonts", OUT / "sumber" / "fonts")
font_uri = "data:font/woff2;base64," + base64.b64encode((WEB / FONT).read_bytes()).decode()
css_one = sub(re.escape(FONT), font_uri, files["style.css"])

one = sub(r'\s*<link rel="icon"[^>]*>', "", html)
one = sub(r'<link rel="stylesheet" href="style\.css">', f"<style>\n{css_one}\n  </style>", one)
one = re.sub(r'<script src="([\w-]+\.js)"></script>',
             lambda m: f"<!-- {m[1]} --><script>\n{files[m[1]].replace('</script', '<\\/script')}\n  </script>", one)
(OUT / "guardian-demo.html").write_text(one, encoding="utf-8")
shutil.copy(DEMO / "BACA-SAYA.md", OUT)
print(shutil.make_archive(str(OUT), "zip", OUT.parent, OUT.name))
