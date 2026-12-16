"""Seleksi frame rekaman kacamata sebelum labeling (plan 9A.8).

    model/local/.venv/Scripts/python model/select_frames.py dataset_raw/dataset_raw --out dataset_raw/selected

Per sesi: ambil 1 dari tiap --step frame, buang --blur-pct persen frame paling blur di sesi itu (variansi
Laplacian; relatif per sesi karena ketajaman kamera beda tiap preset) dan frame yang hampir sama dengan frame
terpilih sebelumnya (dHash 16x16, jarak Hamming <= --sim dari 256 bit). Hasil disalin datar ke
--out dengan nama S001_000123.jpg, sehingga sesi asal tetap diketahui saat split train/val/test per sesi.
"""
import argparse, csv, shutil
from pathlib import Path

import cv2
import numpy as np


def dhash(gray, n=16):
    small = cv2.resize(gray, (n + 1, n), interpolation=cv2.INTER_AREA)
    return (small[:, 1:] > small[:, :-1]).flatten()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src', type=Path, help='folder berisi S001_.../frames')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--step', type=int, default=5, help='ambil 1 dari tiap N frame')
    ap.add_argument('--blur-pct', type=float, default=15, help='persen frame paling blur yang dibuang per sesi')
    ap.add_argument('--sim', type=int, default=10, help='jarak dHash maksimum dianggap duplikat (0-256)')
    a = ap.parse_args()

    a.out.mkdir(parents=True, exist_ok=True)
    rows = []
    for sess in sorted(p for p in a.src.iterdir() if (p / 'frames').is_dir()):
        sid = sess.name.split('_')[0]
        frames = sorted((sess / 'frames').glob('*.jpg'))
        cand = []
        for f in frames[::a.step]:
            img = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE)
            if img is not None:
                cand.append((f, cv2.Laplacian(img, cv2.CV_64F).var(), dhash(img)))
        if not cand:
            continue
        thr = np.percentile([c[1] for c in cand], a.blur_pct)
        kept, n_blur, n_dup, last = 0, 0, 0, None
        for f, sharp, h in cand:
            if sharp < thr:
                n_blur += 1
                continue
            if last is not None and np.count_nonzero(h != last) <= a.sim:
                n_dup += 1
                continue
            last = h
            shutil.copy(f, a.out / f'{sid}_{f.name}')
            kept += 1
        rows.append([sess.name, len(frames), kept, n_blur, n_dup])
        print(f'{sess.name}: {len(frames)} frame -> {kept} dipilih (blur {n_blur}, mirip {n_dup})')
    with open(a.out / 'selection_log.csv', 'w', newline='') as fp:
        w = csv.writer(fp)
        w.writerow(['sesi', 'frame_total', 'dipilih', 'buang_blur', 'buang_mirip'])
        w.writerows(rows)
    print('total dipilih:', sum(r[2] for r in rows), '->', a.out)


if __name__ == '__main__':
    main()
