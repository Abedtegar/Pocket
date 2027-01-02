"""Web statis: id yang dipakai JS harus ada di HTML, aset versi sinkron, dan form cocok dengan EDITABLE."""
import re
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from guardian.config import EDITABLE, Config
from guardian.context import AppContext
from guardian.engine.event_engine import SEVERITY
from guardian.state import State

WEB = Path(__file__).resolve().parent.parent / "web"
SCRIPTS = ["app.js", "automation.js", "talk.js", "listen.js", "call.js", "devices.js"]


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("js", SCRIPTS)
def test_ids_used_by_js_exist(js):
    html, src = read("index.html"), read(js)
    ids = re.findall(r'id="([^"]+)"', html)
    assert len(ids) == len(set(ids)), "id ganda di index.html"
    used = set(re.findall(r'\$\("#([\w-]+)', src)) | set(re.findall(r'\$\$\("#([\w-]+)', src))
    assert used and used <= set(ids), used - set(ids)


def test_icons_and_screens_exist():
    html, app = read("index.html"), read("app.js")
    symbols = set(re.findall(r'<symbol id="i-([\w-]+)"', html))
    used = set(re.findall(r'href="#i-([\w-]+)"', html)) | set(re.findall(r'icon\("([\w-]+)"', app))
    used |= set(re.findall(r'btn\("\w+", s, "[^"]+", "(\w+)"\)', read("automation.js")))
    assert used <= symbols, used - symbols
    screens = set(re.findall(r'<section id="tab-(\w+)"', html))
    assert set(re.findall(r'data-(?:tab|go)="(\w+)"', html)) == screens


def test_settings_form_matches_editable():
    for sec, key in re.findall(r'name="(\w+)\.(\w+)"', read("index.html")):
        assert key in EDITABLE[sec], f"{sec}.{key}"


def test_history_filter_lists_all_event_types():
    sel = re.search(r'<select[^>]*id="hist-type".*?</select>', read("index.html"), re.S)[0]
    assert set(re.findall(r'value="(\w+)"', sel)) == set(SEVERITY)


def test_blockly_blocks_known_by_server():
    from guardian.automation.blocks import KNOWN
    js = read("automation.js")
    assert set(re.findall(r"B\.(guardian_\w+) = ", js)) == {t for t in KNOWN if t.startswith("guardian_")}
    assert set(re.findall(r'blk\("(guardian_\w+)"', js)) <= KNOWN


def test_service_worker_versions_match_index():
    html, sw = read("index.html"), read("sw.js")
    assert set(re.findall(r'"(/[\w.-]+\?v=\d+)"', html)) == set(re.findall(r'"(/[\w.-]+\?v=\d+)"', sw))


def test_web_version_matches_cache():
    """APK memilih berkas yang lebih baru antara bawaannya dan milik vest dari angka ini."""
    assert re.search(r'name="guideo-web" content="(\d+)"', read("index.html"))[1] == re.search(r'"guideo-v(\d+)"', read("sw.js"))[1]


def test_offline_automation_matches_server():
    """Gagal di sini: jalankan tools/make_automation_default.py."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("mad", WEB.parent / "tools" / "make_automation_default.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert read("automation-default.json") == mod.build()


def test_dashboard_needs_no_internet():
    """Skrip dan gaya harus dari Orange Pi sendiri; hanya gambar peta (TILE) dan tautan yang boleh ke luar."""
    assert not re.findall(r'(?:src|href)="https?://[^"]+"', read("index.html"))
    assert "unpkg" not in read("automation.js") + read("sw.js") + read("app.js")
    base = re.search(r'BLOCKLY = "/([^"]+)"', read("automation.js"))[1]
    for f in ("blockly.min.js", "msg/id.js", "media/sprites.png"):
        assert (WEB / base / f).is_file()


@pytest.mark.parametrize("page,js", [("/", "/app.js"), ("/lama/", "/lama/app.js")])
def test_pages_and_assets_served(tmp_path, page, js):
    from guardian.api.main import create_app
    cfg = Config({"storage": {"db": str(tmp_path / "g.db")}}, WEB.parent)
    cfg.env["WEB_PASSWORD_HASH"] = ""
    cfg.env["SESSION_SECRET"] = "uji"
    with TestClient(create_app(AppContext(cfg=cfg, state=State(), bus=None, db=None, snapshots=None))) as c:
        html = c.get(page)
        assert html.status_code == 200 and js in html.text
        for path in re.findall(r'(?:src|href)="(/[^"#]+)"', html.text):
            r = c.get(path)
            assert r.status_code == 200, path
            assert ("immutable" in r.headers["cache-control"]) == path.startswith("/vendor/")


def test_every_field_has_a_label():
    """Pembaca layar membaca label; tulisan contoh (placeholder) saja tidak cukup."""
    html = read("index.html")
    linked = set(re.findall(r'<label[^>]* for="([^"]+)"', html))
    inside = "".join(re.findall(r"<label\b.*?</label>", html, re.S))
    for tag in re.findall(r"<(?:input|select|textarea)\b[^>]*>", html):
        field = re.search(r'id="([^"]+)"', tag)
        ok = "aria-label" in tag or tag in inside or (field and field.group(1) in linked) or 'type="hidden"' in tag
        assert ok, f"tanpa label: {tag}"


def test_no_emoji_as_icons():
    """Ikon dari satu set SVG; emoji dan simbol tampil berbeda di tiap HP."""
    for name in ["index.html", *SCRIPTS]:
        found = re.findall("[\u2600-\u27bf\u25a0-\u25ff\u23e9-\u23ff\u26f6\U0001f000-\U0001faff]", read(name))
        assert not found, (name, found)


def test_status_lists_broken_parts(tmp_path):
    """Halaman Detail menaruh yang rusak di atas; kalimatnya dari vest."""
    from guardian.api.status import build_status
    ctx = AppContext(cfg=Config({"_root": str(tmp_path), "web": {}, "power": {"enabled": True}}), state=State(), bus=None, db=None, snapshots=None)
    ctx.state.update("panic", enabled=True, ok=False)
    ctx.state.update("power", level="unknown")
    faults = build_status(ctx)["faults"]
    assert set(faults) >= {"button", "power"} and "Tombol darurat" in faults["button"]
    ctx.state.update("panic", ok=True)
    ctx.state.update("power", level="normal", pct=80)
    assert not {"button", "power"} & set(build_status(ctx)["faults"])


def test_fight_choices_match_contract():
    """Nama mode di kartu Perangkat = mode di model/perkelahian/KONTRAK.md bagian 4."""
    table = re.search(r"const FIGHT = \{(.*?)\n  \};", read("devices.js"), re.S)[1]
    assert re.findall(r"^    (\w+): \[", table, re.M) == ["mati", "vest", "hp", "gabungan"]


def test_service_worker_leaves_recordings_alone():
    """Klip dan rekaman diminta sepotong-sepotong (206) dan tidak boleh tersimpan di cache browser."""
    sw = read("sw.js")
    for path in ("/api", "/ws", "/snapshots", "/audio", "/clips"):
        assert f'startsWith("{path}")' in sw, path
