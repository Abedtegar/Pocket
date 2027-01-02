"""Melatih lanjutan MoViNet-A0-Stream: "perkelahian" atau bukan, di setiap gambar.

    python ekspor_movinet.py work/movinet_a0_stream/ckpt-1               # sekali saja: membuat work/movinet_a0.pt
    python latih_movinet.py --data ../../sbc/dataset_raw                 # -> work/movinet.pt dan work/movinet.onnx
    python skor.py work/movinet.onnx --keluar work/skor_movinet.csv      # lalu evaluasi.py

Latihan dua tahap (data publik dulu): jalankan dengan --data <folder publik>, lalu lagi dengan --awal work/movinet.pt --data <adegan peran>.
Data publik harus disusun dulu seperti KONTRAK.md bagian 5.

Yang dilatih hanya sesi `latih`. Epoch terbaik dipilih dari sesi `ambang`; sesi `uji` tidak pernah disentuh.
"""
import argparse
import copy
import random
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

from data import load_sessions
from ekspor_movinet import MoViNet, export
from skor import GAP_S, at_fps                      # skor.py juga memasang path ke sbc/
from guardian.fight.detector import prepare

CLIP, SKIP = 50, 10                                 # gambar per potongan (10 s); 10 pertama = pemanasan, tidak dinilai


def runs(sessions) -> list[tuple[list[Path], list[float]]]:
    """Urutan gambar 5 fps tanpa jeda panjang, dengan label 0/1 per gambar."""
    out = []
    for s in sessions:
        last = None
        for i in at_fps(s.t):
            if last is None or s.t[i] - last > GAP_S:
                out.append(([], []))
            last = s.t[i]
            out[-1][0].append(s.frames[i])
            out[-1][1].append(float(s.is_fight(last)))
    return [r for r in out if len(r[0]) > SKIP]


def batch(clips, augment: bool):
    """[(run, awal)] -> gambar [b, CLIP, 3, 172, 172], label, dan bobot (0 = pemanasan atau tambalan)."""
    images, labels, used = np.zeros((len(clips), CLIP, 3, 172, 172), np.float32), np.zeros((len(clips), CLIP)), np.zeros((len(clips), CLIP))
    for k, ((frames, y), start) in enumerate(clips):
        part = np.concatenate([prepare(f.read_bytes()) for f in frames[start:start + CLIP]])
        if augment:                                 # sama untuk seluruh potongan, supaya gerakannya tidak rusak
            if random.random() < 0.5:
                part = part[..., ::-1]
            part = np.clip((part - 0.5) * random.uniform(0.7, 1.3) + 0.5 + random.uniform(-0.15, 0.15), 0, 1)
        n = len(part)
        images[k, :n], labels[k, :n], used[k, SKIP:n] = part, y[start:start + CLIP], 1
    return (torch.from_numpy(a).float() for a in (images, labels, used))


def main() -> None:
    here = Path(__file__).parent
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=here.parents[1] / "sbc/dataset_raw")
    ap.add_argument("--awal", type=Path, default=here / "work/movinet_a0.pt")
    ap.add_argument("--keluar", type=Path, default=here / "work/movinet.onnx")
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--langkah", type=int, default=100, help="jumlah batch per epoch")
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--lr", type=float, default=1e-4, help="kepala baru memakai 10x lipatnya")
    a = ap.parse_args()
    random.seed(0), torch.manual_seed(0)
    sessions = load_sessions(a.data)
    train, val = (runs([s for s in sessions if s.part == p]) for p in ("latih", "ambang"))
    fight = [(r, i) for r in train for i, y in enumerate(r[1]) if y]
    calm = [(r, i) for r in train for i, y in enumerate(r[1]) if not y]
    if not fight or not calm or not val:
        raise SystemExit("Perlu sesi `latih` yang berisi perkelahian dan bukan, serta minimal satu sesi `ambang`")
    print(f"latih {len(fight)} gambar perkelahian + {len(calm)} bukan; ambang {sum(len(r[0]) for r in val)} gambar")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    net = MoViNet()
    net.load_state_dict(torch.load(a.awal, map_location="cpu", weights_only=True))
    net.to(device).eval()                           # batch-norm dibekukan: batch kecil merusaknya, dan hasilnya harus sama dengan di vest
    new = list(net.classifier.parameters())
    opt = torch.optim.AdamW([{"params": [p for n, p in net.named_parameters() if not n.startswith("classifier")], "lr": a.lr},
                             {"params": new, "lr": a.lr * 10}], weight_decay=1e-4)

    def loss_of(clips, augment=False):
        x, y, used = (v.to(device) for v in batch(clips, augment))
        logit, _ = net(x, {k: v.to(device) for k, v in net.zeros(len(clips)).items()})
        each = F.binary_cross_entropy_with_logits(logit[..., 0], y, reduction="none") * used
        return each.sum() / used.sum().clamp(min=1)

    def pick():
        """Separuh potongan berisi perkelahian. Gambar terpilih jatuh di tempat acak dalam potongannya, sesudah pemanasan."""
        run, i = random.choice(fight if random.random() < 0.5 else calm)
        return run, min(max(0, i - random.randrange(SKIP, CLIP)), max(0, len(run[0]) - CLIP))

    held = [(r, i) for r in val for i in range(0, max(1, len(r[0]) - SKIP), CLIP - SKIP)]
    best, keep = float("inf"), None
    for epoch in range(a.epochs):
        total = 0.0
        for _ in range(a.langkah):
            opt.zero_grad()
            loss = loss_of([pick() for _ in range(a.batch)], augment=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            total += loss.item()
        with torch.no_grad():
            now = float(np.mean([loss_of(held[i:i + a.batch]).item() for i in range(0, len(held), a.batch)]))
        print(f"epoch {epoch + 1}: latih {total / a.langkah:.3f}, ambang {now:.3f}{' *' if now < best else ''}", flush=True)
        if now < best:
            best, keep = now, copy.deepcopy(net.state_dict())
    net.load_state_dict(keep)
    torch.save(keep, a.keluar.with_suffix(".pt"))
    export(net, a.keluar, f"dilatih dari {len(fight)} gambar perkelahian, loss ambang {best:.3f}")


if __name__ == "__main__":
    main()
