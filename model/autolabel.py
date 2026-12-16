"""Auto-label (pre-label) frame rekaman kacamata dengan model terlatih, untuk dikoreksi di Roboflow.

    cd D:/KERJA/Kacamata/Pocket
    model/local/.venv/Scripts/python model/autolabel.py dataset_raw/S009_2026-12-11_pisau_dan_gunting

Hasil (default dataset_raw/autolabel/<SESI>/) = HANYA isi upload Roboflow (format YOLOv5, seret folder ini):
    images/S009_000119.jpg  labels/S009_000119.txt  data.yaml      <- nama berawalan sesi (split per sesi tetap jalan)
Di folder terpisah dataset_raw/autolabel/<SESI>_cek/ (jangan di-upload):
    autolabel.csv             per frame: jumlah kotak per kelas, conf tertinggi, status
    cek_manual.txt            frame dengan deteksi lemah (>= --weak tapi < --conf): kemungkinan benda terlewat
    preview/                  gambar + kotak (hanya bila --preview); abu-abu = deteksi lemah, tidak masuk label

Deteksi digabung dari beberapa ukuran input (--sizes, membantu benda kecil) lalu NMS per kelas. Model COCO sudah
dicoba dan tidak mendeteksi pisau/gunting di frame kacamata, jadi tidak dipakai. Label ini harus dicek sebelum
training: model v5 masih sering salah pada pisau (terlewat, tertukar HP/lengan/gunting) dan gunting di cahaya redup.
"""
import argparse, csv, shutil, sys
from pathlib import Path

import cv2
import torch
import torchvision
import yaml

ROOT = Path(__file__).resolve().parent
YOLO = ROOT / 'local' / 'yolov5'
DEF_W = ROOT / 'local' / 'work' / 'hasil_v5' / 'train' / 'weights' / 'best.pt'
COLORS = [(0, 200, 255), (255, 80, 80)]


def load(weights, device):
    m = torch.hub.load(str(YOLO), 'custom', path=str(weights), source='local', verbose=False)
    m.to(device).eval()
    m.conf, m.iou, m.max_det = 0.05, 0.6, 50
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('session', type=Path, help='folder sesi (berisi frames/ dan meta.json) atau folder gambar')
    ap.add_argument('--out', type=Path, help='default dataset_raw/autolabel/<SESI>')
    ap.add_argument('--weights', type=Path, default=DEF_W)
    ap.add_argument('--names', default='gunting,pisau', help='nama kelas sesuai urutan model --weights')
    ap.add_argument('--sizes', default='320,480', help='ukuran input yang digabung')
    ap.add_argument('--conf', type=float, default=0.30, help='ambang kotak masuk label')
    ap.add_argument('--weak', type=float, default=0.10, help='deteksi >= weak tapi < conf -> masuk cek_manual.txt')
    ap.add_argument('--step', type=int, default=1, help='ambil 1 dari tiap N frame')
    ap.add_argument('--preview', action='store_true', help='simpan gambar berkotak ke <SESI>_cek/preview/')
    a = ap.parse_args()

    src = a.session / 'frames' if (a.session / 'frames').is_dir() else a.session
    sid = a.session.name.split('_')[0]
    meta = a.session / 'meta.json'
    if meta.exists():
        import json
        sid = json.load(open(meta, encoding='utf-8')).get('session_id', sid)
    out = a.out or ROOT.parent / 'dataset_raw' / 'autolabel' / sid
    names = a.names.split(',')
    sizes = [int(s) for s in a.sizes.split(',')]
    frames = sorted(p for p in src.iterdir() if p.suffix.lower() in ('.jpg', '.jpeg', '.png'))[::a.step]
    if not frames:
        sys.exit(f'tidak ada gambar di {src}')

    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    sys.path.insert(0, str(YOLO))
    model = load(a.weights, device)
    print(f'{len(frames)} frame dari {src} | sesi {sid} | {device} | ukuran {sizes}')

    cek = out.parent / f'{out.name}_cek'
    prev = cek / 'preview'
    cek.mkdir(parents=True, exist_ok=True)
    for sub in ('images', 'labels'):
        (out / sub).mkdir(parents=True, exist_ok=True)
    if a.preview:
        prev.mkdir(parents=True, exist_ok=True)
    yaml.safe_dump({'train': 'images', 'val': 'images', 'nc': len(names), 'names': names},
                   open(out / 'data.yaml', 'w'), sort_keys=False)

    rows, review = [], []
    for i, f in enumerate(frames):
        img = cv2.imread(str(f))
        if img is None:
            continue
        rgb = img[:, :, ::-1]
        h, w = img.shape[:2]
        dets = []                                              # [x1, y1, x2, y2, conf, cls] piksel
        with torch.no_grad():
            for s in sizes:
                dets += model(rgb, size=s).xyxy[0].cpu().tolist()
        if dets:
            t = torch.tensor(dets)
            keep = torchvision.ops.batched_nms(t[:, :4], t[:, 4], t[:, 5].long(), 0.5)
            dets = t[keep].tolist()
        strong = [d for d in dets if d[4] >= a.conf]
        weak = [d for d in dets if a.weak <= d[4] < a.conf]

        name = f'{sid}_{f.stem}'
        shutil.copy(f, out / 'images' / f'{name}{f.suffix.lower()}')
        lines = []
        for x1, y1, x2, y2, c, k in strong:
            x1, x2 = max(0, x1), min(w, x2)
            y1, y2 = max(0, y1), min(h, y2)
            lines.append(f'{int(k)} {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}')
        (out / 'labels' / f'{name}.txt').write_text('\n'.join(lines))

        cnt = [sum(int(d[5]) == k for d in strong) for k in range(len(names))]
        status = 'berlabel' if strong else ('lemah' if weak else 'kosong')
        if weak:
            review.append(f'{name}\tlemah: ' + ', '.join(f'{names[int(d[5])]} {d[4]:.2f}' for d in weak))
        rows.append([name, *cnt, round(max((d[4] for d in dets), default=0), 3), status])

        if a.preview:
            vis = img.copy()
            for x1, y1, x2, y2, c, k in dets:
                if c < a.weak:
                    continue
                col = COLORS[int(k) % 2] if c >= a.conf else (128, 128, 128)
                cv2.rectangle(vis, (int(x1), int(y1)), (int(x2), int(y2)), col, 2)
                cv2.putText(vis, f'{names[int(k)]} {c:.2f}', (int(x1), max(12, int(y1) - 4)), 0, 0.5, col, 1)
            cv2.imwrite(str(prev / f'{name}.jpg'), vis)
        if (i + 1) % 100 == 0:
            print(f'  {i + 1}/{len(frames)}', flush=True)

    with open(cek / 'autolabel.csv', 'w', newline='') as fh:
        csv.writer(fh).writerows([['frame', *names, 'conf_max', 'status'], *rows])
    (cek / 'cek_manual.txt').write_text('\n'.join(review) + '\n')
    tot = {n: sum(r[1 + k] for r in rows) for k, n in enumerate(names)}
    st = {s: sum(r[-1] == s for r in rows) for s in ('berlabel', 'lemah', 'kosong')}
    print(f'selesai -> upload ke Roboflow: {out}\n  cek: {cek}\n  kotak: {tot}\n  frame: {st}  (lemah = ada deteksi {a.weak}-{a.conf}, cek di cek_manual.txt)')


if __name__ == '__main__':
    main()
