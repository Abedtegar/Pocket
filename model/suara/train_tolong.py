"""Melatih pengenal kata "tolong" dari rekaman sendiri -> tolong.onnx (dijalankan di laptop, butuh torch dan ffmpeg).

    python model/suara/train_tolong.py                      # rekaman dari model/suara/rekaman/

Susunan: rekaman/<nama orang>/<tolong|teriak|lain>/*.wav (format lain juga bisa). Dibuat dengan sbc/tools/record_voice.py.
Orang yang dipakai menguji TIDAK pernah dipakai melatih: tanpa itu hasilnya terlihat bagus padahal hanya hafal suaranya.
Masukan model = guardian/audio/mel.py yang juga dipakai vest. Rekaman jangan dimasukkan ke git (repo publik).
"""
from __future__ import annotations

import argparse
import random
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "sbc"))
from guardian.audio.detector import SENSITIVITY, WORD_CLASSES  # noqa: E402
from guardian.audio.mel import PATCH, RATE, log_mel  # noqa: E402

MIN_PEOPLE = 20


def load(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(RATE), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def active(x: np.ndarray) -> tuple[int, int]:
    """Bagian yang berisi suara (bukan jeda sebelum dan sesudahnya)."""
    n = RATE // 50
    lv = np.sqrt((x[:len(x) // n * n].reshape(-1, n) ** 2).mean(1))
    on = np.flatnonzero(lv > max(lv.max() * 0.1, 1e-4))
    return (int(on[0]) * n, int(on[-1] + 1) * n) if len(on) else (0, len(x))


def crop(x: np.ndarray, rng: np.random.Generator, label: int, train: bool) -> np.ndarray:
    """Satu jendela 0,975 s. Kata boleh terpotong sedikit, seperti yang terjadi pada jendela bergeser di vest."""
    a, b = active(x)
    if label == WORD_CLASSES.index("tolong") and b - a > PATCH:
        b = a + PATCH                               # "toloooong": awal katanya yang membedakan dari teriakan
    slack = RATE // 10 if train else 0
    lo, hi = min(b - PATCH, a) - slack, max(b - PATCH, a) + slack
    s = int(rng.integers(lo, hi + 1)) if train else (lo + hi) // 2
    x = np.pad(x, (max(0, -s), max(0, s + PATCH - len(x))))
    return x[max(0, s):max(0, s) + PATCH].copy()


def augment(x: np.ndarray, rng: np.random.Generator, noises: list[np.ndarray]) -> np.ndarray:
    k = rng.uniform(0.85, 1.2)                      # kecepatan dan tinggi suara: orang dewasa -> anak
    t = (np.arange(PATCH) - PATCH / 2) * k + PATCH / 2
    x = np.interp(t, np.arange(PATCH), x, left=0, right=0)
    x = x / max(1e-4, np.abs(x).max()) * 10 ** rng.uniform(-1.3, 0)
    rms = np.sqrt((x ** 2).mean())
    if rng.random() < 0.7:
        n = noises[rng.integers(len(noises))] if noises and rng.random() < 0.6 else rng.standard_normal(PATCH)
        n = np.resize(n, PATCH)
        x = x + n / max(1e-4, np.sqrt((n ** 2).mean())) * rms * 10 ** (-rng.uniform(3, 30) / 20)
    return np.clip(x * 1.5 if rng.random() < 0.1 else x, -1, 1).astype(np.float32)   # teriakan sering terpotong mikrofon


def build_model():
    from torch import nn

    class Net(nn.Module):
        def __init__(self):
            super().__init__()

            def block(i, o, s):
                return [nn.Conv2d(i, i, 3, s, 1, groups=i, bias=False), nn.BatchNorm2d(i), nn.ReLU(),
                        nn.Conv2d(i, o, 1, bias=False), nn.BatchNorm2d(o), nn.ReLU()]
            self.f = nn.Sequential(nn.Conv2d(1, 24, 5, 2, 2, bias=False), nn.BatchNorm2d(24), nn.ReLU(),
                                   *block(24, 48, 2), *block(48, 64, 1), *block(64, 96, 2), *block(96, 96, 1), *block(96, 128, 2))
            self.out = nn.Linear(128, len(WORD_CLASSES))
            self.drop = nn.Dropout(0.3)

        def forward(self, mel):                     # [N, 96, 64] -> skor mentah
            return self.out(self.drop(self.f(mel.unsqueeze(1)).mean((2, 3))))
    return Net()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=HERE / "rekaman")
    ap.add_argument("--out", type=Path, default=HERE / "tolong.onnx")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--copies", type=int, default=6, help="variasi tiap rekaman per epoch")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    import torch
    from torch import nn
    torch.manual_seed(a.seed)
    rng = np.random.default_rng(a.seed)

    clips = [(d.name, WORD_CLASSES.index(c.name), load(f)) for d in sorted(a.data.iterdir()) if d.is_dir()
             for c in sorted(d.iterdir()) if c.name in WORD_CLASSES for f in sorted(c.iterdir()) if f.is_file()]
    clips = [c for c in clips if len(c[2]) > RATE // 10]
    word = WORD_CLASSES.index("tolong")
    speakers = sorted({p for p, y, _ in clips if y == word})
    if len(speakers) < 5:
        sys.exit(f"Baru {len(speakers)} orang yang merekam 'tolong' di {a.data}; minimal 5 untuk mencoba, {MIN_PEOPLE}+ untuk dipakai.")
    random.Random(a.seed).shuffle(speakers)
    test = set(speakers[:max(2, len(speakers) // 5)])
    others = sorted({p for p, _, _ in clips} - set(speakers))       # hanya contoh bukan "tolong"
    test |= set(others[::5])
    train_c, test_c = [c for c in clips if c[0] not in test], [c for c in clips if c[0] in test]
    count = [[sum(y == k for _, y, _ in s) for k in range(len(WORD_CLASSES))] for s in (train_c, test_c)]
    print(f"{len(speakers)} orang mengucapkan 'tolong', {len(test & set(speakers))} di antaranya hanya untuk menguji")
    print("jumlah rekaman", {"latih": dict(zip(WORD_CLASSES, count[0])), "uji": dict(zip(WORD_CLASSES, count[1]))})

    noises = [x for _, y, x in train_c if y == 0]
    net = build_model()
    print(f"{sum(p.numel() for p in net.parameters()) / 1000:.0f} ribu parameter")
    copies = [max(1, a.copies // 3), a.copies, a.copies]
    weight = torch.tensor([1 / (n * c) if n else 0.0 for n, c in zip(count[0], copies)], dtype=torch.float32)   # kelas kosong: 0
    weight = (weight / weight.max()).clamp(0.2) * (weight > 0)
    loss_fn = nn.CrossEntropyLoss(weight, label_smoothing=0.05)
    opt = torch.optim.AdamW(net.parameters(), 3e-3, weight_decay=1e-3)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, a.epochs)
    xt = np.stack([log_mel(crop(x, rng, y, False)) for _, y, x in test_c])
    yt = np.array([y for _, y, _ in test_c])
    t0 = time.time()
    for ep in range(a.epochs):
        net.train()
        items = [c for c in train_c for _ in range(copies[c[1]])]
        rng.shuffle(order := np.arange(len(items)))
        total = 0.0
        for i in range(0, len(order) - 1, 64):
            part = [items[j] for j in order[i:i + 64]]
            mel = np.stack([log_mel(augment(crop(x, rng, y, True), rng, noises)) for _, y, x in part])
            for m in mel:                           # SpecAugment: satu pita nada dan satu potong waktu dihapus
                f, t = rng.integers(0, 56), rng.integers(0, 84)
                m[:, f:f + rng.integers(0, 9)] = m.mean()
                m[t:t + rng.integers(0, 13)] = m.mean()
            loss = loss_fn(net(torch.from_numpy(mel)), torch.tensor([y for _, y, _ in part]))
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += loss.item() * len(part)
        sched.step()
        if ep % 5 == 4 or ep == a.epochs - 1:
            net.eval()
            with torch.no_grad():
                acc = (net(torch.from_numpy(xt)).argmax(1).numpy() == yt).mean()
            print(f"epoch {ep + 1:3d}  loss {total / len(order):.3f}  benar di orang uji {acc:.1%}  ({time.time() - t0:.0f} s)", flush=True)

    net.eval()
    final = nn.Sequential(net, nn.Softmax(1)).eval()    # export mengembalikan mode semula; tanpa ini dropout aktif lagi
    a.out.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(final, torch.zeros(1, 96, 64), str(a.out), input_names=["mel"], output_names=["scores"],
                      dynamic_axes={"mel": {0: "n"}, "scores": {0: "n"}}, opset_version=17, dynamo=False)
    import onnxruntime as ort
    p = ort.InferenceSession(str(a.out)).run(None, {"mel": xt})[0]
    with torch.no_grad():
        assert np.abs(p - final(torch.from_numpy(xt)).numpy()).max() < 1e-3, "hasil ONNX berbeda dari model latihan"
    print("\nDi orang yang belum pernah didengar model, per satu ucapan:")
    for name, (_, _, th) in SENSITIVITY.items():
        hit, wrong = (p[yt == word, word] >= th).mean(), (p[yt != word, word] >= th).mean()
        print(f"  sensitivitas {name:6} (skor >= {th}): 'tolong' dikenali {hit:.0%}, suara lain salah dikira 'tolong' {wrong:.1%}")
    print(f"tersimpan: {a.out} ({a.out.stat().st_size // 1024} KB)")
    if len(speakers) < MIN_PEOPLE:
        print(f"PERINGATAN: baru {len(speakers)} orang. Angka di atas belum bisa dipercaya; kumpulkan {MIN_PEOPLE}+ orang, termasuk anak-anak.")


if __name__ == "__main__":
    main()
