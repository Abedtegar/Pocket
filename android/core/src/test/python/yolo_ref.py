"""Jawaban acuan detektor vest untuk YoloTest: gambar PNG + hasil deteksinya ke FOLDER (argumen 1)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "sbc"))

import cv2  # noqa: E402

from guardian.config import load_config  # noqa: E402
from guardian.vision.detector import Detector  # noqa: E402

out = Path(sys.argv[1])
cfg = load_config()
det = Detector(cfg.section("vision"), cfg.base_dir)
sheet = cv2.imread(str(ROOT / "model/hasil_v5/test/val_batch0_labels.jpg"))
# (x, y, lebar, tinggi potongan) -> ukuran gambar: sama dengan kamera, diperbesar, diperkecil, tegak (ada bingkai kiri-kanan)
cases = [((1120, 600, 160, 120), (320, 240)), ((800, 600, 160, 120), (160, 120)), ((1120, 360, 160, 120), (640, 480)),
         ((1120, 120, 160, 120), (320, 240)), ((1120, 600, 160, 120), (240, 320)), ((0, 0, 352, 352), (352, 352)), ((0, 0, 160, 120), (317, 211))]
refs = []
for i, ((x, y, w, h), size) in enumerate(cases):
    img = cv2.resize(sheet[y:y + h, x:x + w], size)
    cv2.imwrite(str(out / f"{i}.png"), img)
    refs.append({"file": f"{i}.png", "dets": det.detect(img, 0.1, 0.45)[0]})
cv2.imwrite(str(out / "kamera.jpg"), cv2.resize(sheet[600:720, 1120:1280], (320, 240)), [cv2.IMWRITE_JPEG_QUALITY, 90])
(out / "ref.json").write_text(json.dumps({"model": str(det.model_path), "cases": refs}))
