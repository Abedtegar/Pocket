"""YOLOv5n satu kelas "perkelahian" sebagai pembanding, dari sesi yang sama dengan MoViNet.

    python latih_yolo.py siapkan --data ../../sbc/dataset_raw   # -> work/yolo/{latih,ambang}/images + perlu_dilabeli.txt
    # beri kotak pada gambar di perlu_dilabeli.txt (satu kotak mengelilingi semua yang berkelahi), format YOLO,
    # simpan di labels/ dengan nama yang sama. Gambar tanpa perkelahian sudah diberi label kosong.
    # aksi.csv dibetulkan? Jalankan `siapkan` lagi: gambar perkelahian tanpa kotak diminta lagi.
    python latih_yolo.py latih                                  # butuh model/local/yolov5 seperti model pisau/gunting
    python skor.py work/yolo.onnx --keluar work/skor_yolo.csv   # lalu evaluasi.py

Sesi `uji` tidak pernah disalin ke sini. YOLOv5 dan bobot yolov5n.pt berlisensi AGPL-3.0.
"""
import argparse
import shutil
import sys
from pathlib import Path

from data import load_sessions

HERE = Path(__file__).resolve().parent
WORK = HERE / "work/yolo"


def prepare_images(a) -> None:
    todo = []
    for s in load_sessions(a.data):
        if s.part == "uji":
            continue
        for sub in ("images", "labels"):
            (WORK / s.part / sub).mkdir(parents=True, exist_ok=True)
        last = float("-inf")
        for frame, t in zip(s.frames, s.t):
            if t - last < a.jeda:
                continue
            last, name = t, f"{s.id}_{frame.stem}"
            shutil.copy(frame, WORK / s.part / "images" / f"{name}.jpg")
            label = WORK / s.part / "labels" / f"{name}.txt"
            if not s.is_fight(t):
                label.write_text("")
            elif not label.exists() or not label.read_text().strip():      # kosong = dulu dianggap bukan perkelahian
                label.unlink(missing_ok=True)
                todo.append(f"{s.part}/images/{name}.jpg")
    (WORK / "perlu_dilabeli.txt").write_text("\n".join(todo) + "\n")
    print(f"{WORK}: {len(list(WORK.glob('*/images/*.jpg')))} gambar, {len(todo)} perlu diberi kotak")


def train(a) -> None:
    missing = [p.name for p in WORK.glob("*/images/*.jpg") if not (p.parents[1] / "labels" / f"{p.stem}.txt").exists()]
    if missing:
        raise SystemExit(f"{len(missing)} gambar belum diberi label, mis. {missing[0]}")
    (WORK / "data.yaml").write_text(f"path: {WORK}\ntrain: latih/images\nval: ambang/images\nnc: 1\nnames: [perkelahian]\n")
    sys.path.insert(0, str(HERE.parent / "local"))
    from train_v5 import run
    run(["train.py", "--img", 320, "--batch", a.batch, "--epochs", a.epochs, "--patience", 30, "--data", WORK / "data.yaml",
         "--weights", "yolov5n.pt", "--project", WORK / "runs", "--name", "perkelahian", "--exist-ok"])
    best = WORK / "runs/perkelahian/weights/best.pt"
    run(["export.py", "--weights", best, "--include", "onnx", "--img", 320, "--opset", 12, "--simplify"])
    shutil.copy(best.with_suffix(".onnx"), HERE / "work/yolo.onnx")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tahap", choices=["siapkan", "latih"])
    ap.add_argument("--data", type=Path, default=HERE.parents[1] / "sbc/dataset_raw")
    ap.add_argument("--jeda", type=float, default=1.0, help="detik antar-gambar yang diambil")
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--batch", type=int, default=64)
    args = ap.parse_args()
    {"siapkan": prepare_images, "latih": train}[args.tahap](args)
