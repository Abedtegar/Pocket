"""Data rekaman perkelahian: waktu gambar, label, kebocoran latih-uji, alat rekam, dan penilaian skor."""
import csv
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "model/perkelahian"), str(ROOT / "sbc/tools")]
import data  # noqa: E402
import evaluasi as ev  # noqa: E402
import record_fight as rf  # noqa: E402

from guardian import recorder as rec_mod  # noqa: E402
from guardian.config import Config  # noqa: E402
from guardian.recorder import LOG_FIELDS, DatasetRecorder  # noqa: E402
from guardian.state import State  # noqa: E402


def _recorder(root):
    return DatasetRecorder(root, root / "dataset_log.csv", State(), Config({}, root).tz)


def _session(root, sid, part, people, place, actions=(), last=None, frame=b"x"):
    d = root / f"{sid}_x"
    (d / "frames").mkdir(parents=True)
    last = int(max([b for _, _, b in actions], default=0)) + 1 if last is None else last
    for i in range(last + 1):                       # satu gambar per detik
        (d / f"frames/{i + 1:06d}.jpg").write_bytes(frame)
    (d / "times.csv").write_text("frame,t\n" + "".join(f"{i + 1},{i}.000\n" for i in range(last + 1)))
    (d / "aksi.csv").write_text("jenis,mulai_s,selesai_s\n" + "".join(f"{k},{a},{b}\n" for k, a, b in actions))
    (d / "meta.json").write_text(json.dumps({"session_id": sid, "info": {"bagian": part, "pemeran": people, "lokasi": place}}))


def test_recorder_writes_times_and_old_log_still_works(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(rec_mod.time, "monotonic", lambda: clock[0])
    (tmp_path / "dataset_log.csv").write_text(",".join(LOG_FIELDS) + "\n" + "S000" + "," * (len(LOG_FIELDS) - 1) + "\n")
    r = _recorder(tmp_path)
    r.start({"bagian": "latih", "pemeran": ["Budi1"], "lokasi": "Aula"}, {})
    assert r.status()["t"] is None
    for clock[0] in (105.0, 105.2, 106.5):
        r.on_frame(b"jpg", 0.0)
    clock[0] = 107.0
    assert r.status()["t"] == 2.0                   # jam yang sama dengan times.csv
    clock[0] = 109.0                                # kamera putus: alat rekam harus tahu
    assert r.status()["t"] is None
    r.stop()
    assert (r.session_dir / "times.csv").read_text() == "frame,t\n1,0.000\n2,0.200\n3,1.500\n"
    with open(tmp_path / "dataset_log.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [x["session_id"] for x in rows] == ["S000", "S001"] and None not in rows[1] and rows[1]["lokasi"] == "Aula"

    (r.session_dir / "aksi.csv").write_text("jenis,mulai_s,selesai_s\npeluk,0,0.1\npukul,0.5,1.5\n")
    (r.session_dir / "frames/000002.jpg").unlink()
    r.start({"benda": "pisau"}, {})                 # rekaman pisau di folder yang sama dilewati
    r.stop()
    [s] = data.load_sessions(tmp_path)
    assert (s.id, s.part, s.people, s.place, s.t) == ("S001", "latih", ["budi1"], "aula", [0.0, 1.5])
    assert [p.name for p in s.frames] == ["000001.jpg", "000003.jpg"]
    assert [s.is_fight(t) for t in (0.05, 0.5, 1.5, 1.6)] == [False, True, True, False]


@pytest.mark.parametrize("people,place,msg", [(["A"], "lapangan", "orang 'a'"), (["c"], "Aula ", "tempat 'aula'")])
@pytest.mark.parametrize("part", ["latih", "ambang"])
def test_test_people_and_places_must_not_leak(tmp_path, people, place, msg, part):
    _session(tmp_path, "S001", part, ["a", "b"], "aula")
    _session(tmp_path, "S002", "uji", ["d"], "taman")
    assert len(data.load_sessions(tmp_path)) == 2
    _session(tmp_path, "S003", "uji", people, place)
    with pytest.raises(ValueError, match=msg):
        data.load_sessions(tmp_path)


def test_unclear_labels_are_refused(tmp_path):
    _session(tmp_path, "S001", "latih", ["a"], "aula", [("cekik", 1, 2)])
    with pytest.raises(ValueError, match="cekik"):
        data.load_sessions(tmp_path)
    (tmp_path / "S001_x/aksi.csv").unlink()         # hilang bukan berarti tidak ada perkelahian
    with pytest.raises(ValueError, match="aksi.csv tidak ada"):
        data.load_sessions(tmp_path)


def test_actions_without_frames_are_refused_or_cut(tmp_path):
    """Kamera putus di detik 20 sementara adegannya terus ditandai."""
    _session(tmp_path / "a", "S001", "uji", ["a"], "aula", [("pukul", 5, 11), ("tarik", 18, 24)], last=20)
    assert data.load_sessions(tmp_path / "a")[0].actions == [("pukul", 5, 11), ("tarik", 18, 20)]
    _session(tmp_path / "b", "S001", "uji", ["a"], "aula", [("pukul", 40, 46)], last=20)
    with pytest.raises(ValueError, match="tidak punya gambar"):
        data.load_sessions(tmp_path / "b")


def test_guess_clips_skip_a_scene_without_frames(tmp_path, capsys):
    cv2, np = pytest.importorskip("cv2"), pytest.importorskip("numpy")
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg tidak ada")
    img = cv2.imencode(".jpg", np.zeros((240, 320, 3), np.uint8))[1].tobytes()
    _session(tmp_path, "S001", "latih", ["a"], "aula", [("pukul", 5, 11), ("tos", 40, 46), ("peluk", 12, 18)], last=20, frame=img)
    rf.clips(tmp_path, "S001", tmp_path / "out")
    assert "Adegan 2 (tos) dilewati" in capsys.readouterr().out
    assert sorted(p.name for p in (tmp_path / "out/S001").iterdir()) == ["01.mp4", "03.mp4", "kunci.csv"]
    assert "tos" not in (tmp_path / "out/S001/kunci.csv").read_text()


def test_yolo_asks_for_boxes_again_after_labels_are_corrected(tmp_path, monkeypatch):
    import latih_yolo as ly
    monkeypatch.setattr(ly, "WORK", tmp_path / "yolo")
    a = SimpleNamespace(data=tmp_path / "raw", jeda=1.0)
    _session(a.data, "S001", "latih", ["a"], "aula", last=10)
    todo = lambda: (ly.prepare_images(a), (ly.WORK / "perlu_dilabeli.txt").read_text().split())[1]
    assert todo() == []
    (a.data / "S001_x/aksi.csv").write_text("jenis,mulai_s,selesai_s\npukul,2,6\n")
    assert len(todo()) == 5
    (ly.WORK / "latih/labels" / (Path(todo()[0]).stem + ".txt")).write_text("0 0.5 0.5 0.4 0.4\n")
    assert len(todo()) == 4                         # kotak buatan orang tidak dihapus


def _scores(seconds, high, p=0.9):
    return [(s + i / 5, p if any(a <= s < b for a, b in high) else 0.1) for s in range(seconds) for i in range(5)]


def test_filter_needs_three_of_five_seconds_and_waits_60s():
    assert ev.alarms(_scores(60, [(10, 12)]), 0.5) == []
    assert len(ev.alarms(_scores(60, [(10, 11), (12, 13), (14, 15)]), 0.5)) == 1
    assert ev.alarms(_scores(60, [(10, 11), (13, 14), (16, 17)]), 0.5) == []
    a = ev.alarms(_scores(200, [(10, 200)]), 0.5)
    assert len(a) == 4 and all(y - x >= 60 for x, y in zip(a, a[1:]))


def test_evaluation_with_known_answer(tmp_path):
    fights = [("pukul", 100, 106), ("dorong", 120, 126), ("tarik", 400, 406)]
    _session(tmp_path, "S001", "ambang", ["a"], "aula", fights)
    _session(tmp_path, "S002", "uji", ["b"], "taman", [*fights, ("bercanda", 600, 606)])
    sessions = data.load_sessions(tmp_path)
    # ambang: bercanda-nya model berskor 0,6 sehingga ambang harus di atasnya
    low = [(t, 0.6 if 700 <= t < 710 else p) for t, p in _scores(1000, [(100, 106), (120, 126), (400, 406)])]
    # uji: pukul dan dorong terdeteksi walau hanya berjarak 20 s, tarik terlewat, bercanda salah dikira, satu salah lagi
    scores = {"S001": low, "S002": _scores(1000, [(101, 105), (121, 125), (601, 605), (800, 805)])}
    th = ev.pick_threshold(sessions, scores)
    assert 0.6 < th <= 0.9
    r = ev.evaluate([s for s in sessions if s.part == "uji"], scores, th)
    assert r["scenes"] == [("pukul", "taman", True), ("dorong", "taman", True), ("tarik", "taman", False)]
    assert r["false"] == ["taman"] * 2 and r["other"] == [("bercanda", True)]
    assert 960 <= r["seconds"]["taman"] <= 970                  # 1000 s dikurangi tiga perkelahian + 5 s
    text = ev.report(r)
    assert "2/3 = 67%" in text and "tarik: 0/1" in text and "TIDAK LOLOS" in text      # 2 salah dalam 16 menit
    with pytest.raises(ValueError, match="S002"):
        ev.evaluate(sessions, {"S001": low}, th)


def test_filter_numbers_match_the_vest():
    cfg = yaml.safe_load((ROOT / "sbc/config.yaml").read_text())
    assert (ev.NEED, ev.WINDOW, ev.COOLDOWN_S) == (cfg["fight"]["need"], cfg["fight"]["window"], cfg["alerts"]["cooldown_s"]["fight"])


def test_bounds_and_verdict_match_the_design():
    assert [round(ev.poisson_upper(k), 1) for k in (0, 1, 5)] == [3.0, 4.7, 10.5]
    lo, hi = ev.wilson(35, 50)
    assert round(lo, 2) == 0.56 and round(hi, 2) == 0.81
    assert ev.verdict(35, 50, 5, 10.6)[0] == "lolos"
    assert ev.verdict(35, 50, 5, 5)[0] == "belum cukup data"    # laju sebenarnya bisa sampai 2,1 per jam
    assert ev.verdict(40, 49, 0, 4)[0] == "belum cukup data"
    assert ev.verdict(34, 50, 0, 4)[0] == "tidak lolos"
    assert ev.verdict(50, 50, 9, 3)[0] == "tidak lolos"
    assert ev.verdict(0, 0, 0, 0)[0] == "belum cukup data"


def test_scene_lists_match_the_contract():
    assert set(rf.TEXT) == set(data.FIGHT + data.OTHER) and rf.FIGHT == data.FIGHT
    full, trial = rf.scenes(False), rf.scenes(True)
    assert len(full) == 34 and sum(k in data.FIGHT for k, _, _ in full) == 18 and {k for k, _, _ in full} == set(rf.TEXT)
    assert len(trial) == 18 and {g for _, g, _ in trial} == {"diam", "berjalan", "berlari"}


def test_record_route_passes_actors_and_part(tmp_path):
    from types import SimpleNamespace as NS

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from guardian.api.routes import router
    state, r = State(), _recorder(tmp_path)
    reader = NS(add_frame_callback=lambda cb: None, remove_frame_callback=lambda cb: None)
    camera = NS(active_preset="x", get_sensor=dict, get_preprocess=dict)
    app = FastAPI()
    app.include_router(router)
    app.state.auth = NS(device=lambda token: {"role": "admin"}, enabled=False)
    app.state.ctx = NS(state=state, recorder=r, reader=reader, camera=camera, pipeline=NS(pause=lambda on: None), cfg=Config({}, tmp_path))
    with TestClient(app) as c:
        assert c.post("/api/record/start", json={"lokasi": "aula", "bagian": "uji", "pemeran": ["a", "b"]}).status_code == 200
        assert c.post("/api/record/stop").status_code == 200
        assert c.post("/api/record/start", json={"lokasi": "aula"}).status_code == 200
        c.post("/api/record/stop")
    first, second = (json.loads(p.read_text())["info"] for p in sorted(tmp_path.glob("*/meta.json")))
    assert first["bagian"] == "uji" and first["pemeran"] == ["a", "b"] and "bagian" not in second
