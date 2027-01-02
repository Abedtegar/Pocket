"""Menilai rekaman `ambang` dan `uji` dengan satu model -> CSV `session,t,prob` untuk evaluasi.py.

    sbc/.venv/bin/python model/perkelahian/skor.py work/movinet.onnx --data sbc/dataset_raw --keluar work/skor_movinet.csv
    sbc/.venv/bin/python model/perkelahian/skor.py work/yolo.onnx    --data sbc/dataset_raw --keluar work/skor_yolo.csv

Jenis model dikenali dari bentuknya. Keduanya menilai gambar yang sama (5 per detik) dengan kode yang dipakai vest.
MoViNet: gambar pemanasan tidak ditulis. YOLO: skor = keyakinan kotak tertinggi.
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sbc"))
from data import load_sessions  # noqa: E402

FPS, GAP_S = 5, 1.0


def at_fps(times: list[float]) -> list[int]:
    """Nomor gambar yang diambil supaya lajunya 5 per detik, apa pun laju rekamannya."""
    out, due = [], float("-inf")
    for i, t in enumerate(times):
        if t >= due - 0.02:                         # kelonggaran untuk jam gambar yang tidak rata
            out.append(i)
            due = t + 1 / FPS if t - due > 1 / FPS else due + 1 / FPS
    return out


def open_model(path: Path):
    """fungsi (jpeg, t) -> skor, atau None selama pemanasan."""
    import cv2
    import numpy as np
    import onnxruntime as ort
    if any(o.name == "prob" for o in ort.InferenceSession(str(path), providers=["CPUExecutionProvider"]).get_outputs()):
        from guardian.fight.detector import FightDetector
        det = FightDetector({"model": str(path.resolve()), "gap_s": GAP_S}, Path())

        def score(jpeg, t):
            r = det.process(jpeg, t)
            return r["prob"] if r["warm"] else None
        return score, lambda: setattr(det, "last", None)
    from guardian.vision.detector import Detector
    yolo = Detector({"model": str(path.resolve())}, Path())

    def score(jpeg, t):
        found, _ = yolo.detect(cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR), 0.01, 0.45)
        return max((d["conf"] for d in found), default=0.0)
    return score, lambda: None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("model", type=Path)
    ap.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[2] / "sbc/dataset_raw")
    ap.add_argument("--keluar", type=Path, required=True)
    a = ap.parse_args()
    score, new_session = open_model(a.model)
    with open(a.keluar, "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(["session", "t", "prob"])
        for s in load_sessions(a.data):
            if s.part == "latih":
                continue
            new_session()
            rows = [(s.id, s.t[i], p) for i in at_fps(s.t) if (p := score(s.frames[i].read_bytes(), s.t[i])) is not None]
            out.writerows((sid, f"{t:.3f}", f"{p:.4f}") for sid, t, p in rows)
            print(f"{s.id} ({s.part}): {len(rows)} skor")


if __name__ == "__main__":
    main()
