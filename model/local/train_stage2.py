"""Tahap 2 (plan 9.1): fine-tune data publik + data primer kacamata (Roboflow, ekspor YOLOv5).

    cd model/local
    .venv/Scripts/python train_stage2.py --stage prepare      # susun data primer, split per sesi
    .venv/Scripts/python train_stage2.py --stage train        # fine-tune dari best.pt tahap 1
    .venv/Scripts/python train_stage2.py --stage test         # evaluasi di test primer + ekspor ONNX

Sesi tiap gambar diambil dari awalan nama (S003_000123.jpg). Gambar tanpa awalan (frame yang di-upload
langsung, 000123.jpg) dicocokkan ke frame bernomor sama di dataset_raw/dataset_raw/S*/frames.
Frame yang sama (sesi + nomor) hanya dipakai sekali. Test set = sesi --test-sess (tidak pernah dilatih);
val = val publik + 15% frame terakhir tiap sesi latih (blok berurutan, mengurangi kebocoran).
"""
import argparse, glob, os, re, shutil
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import yaml

from train_local import CLASSES, SYN, ROOT, YOLO, OUT as S1, RUN_NAME as S1_RUN, run

PROJ = (lambda p: p[2] if len(p) > 2 else p[-1])(Path(__file__).resolve().parents)
PRIM = ROOT / 'primary'
RUN2 = 'weapon_v5n_s2_multi'
DATA2 = ROOT / 'data_s2.yaml'


def thumb(path):
    g = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    return None if g is None else cv2.resize(g, (32, 24), interpolation=cv2.INTER_AREA).astype(np.float32)


def prepare(a):
    if a.prepared and Path(a.prepared).resolve() == PRIM.resolve():
        pass                                      # sudah di tempatnya
    elif a.prepared:                              # mis. di Kaggle: work/primary hasil prepare di laptop
        if PRIM.exists():
            shutil.rmtree(PRIM)
        shutil.copytree(a.prepared, PRIM)
    else:
        build_primary(a)
    pub = sorted(str(p) for p in (S1 / 'train' / 'images').iterdir())
    prim = sorted(str(p) for p in (PRIM / 'train' / 'images').iterdir())
    (ROOT / 'train_s2.txt').write_text('\n'.join(pub + prim * a.oversample) + '\n')
    yaml.safe_dump({'path': str(ROOT), 'train': 'train_s2.txt',
                    'val': [str(S1 / 'val' / 'images'), str(PRIM / 'val' / 'images')],
                    'test': str(PRIM / 'test' / 'images'),
                    'nc': len(CLASSES), 'names': CLASSES}, open(DATA2, 'w'), sort_keys=False)
    print(f'train: {len(pub)} publik + {len(prim)} primer x{a.oversample} -> {DATA2}')


def build_primary(a):
    src, raw = Path(a.primary), Path(a.raw)
    names = yaml.safe_load(open(src / 'data.yaml', encoding='utf-8'))['names']
    names = [names[k] for k in sorted(names)] if isinstance(names, dict) else names
    cmap = {i: CLASSES.index(SYN[n.lower().strip()]) for i, n in enumerate(names) if n.lower().strip() in SYN}
    print('kelas primer:', {names[i]: CLASSES[c] for i, c in cmap.items()},
          'dibuang:', [n for i, n in enumerate(names) if i not in cmap])
    sessions = {Path(p).name.split('_')[0]: Path(p) for p in glob.glob(f'{raw}/S*') if Path(p, 'frames').is_dir()}

    items = {}                                    # (sesi, frame) -> (img, rows)
    for img in glob.glob(f'{src}/*/images/*'):
        base = Path(img).name
        m = re.match(r'(S\d+)_(\d+)_', base)
        if m:
            sid, num = m.groups()
        else:
            num = base.split('_')[0]
            im = thumb(img)
            cand = [(np.abs(thumb(p / 'frames' / f'{num}.jpg') - im).mean(), s)
                    for s, p in sessions.items() if (p / 'frames' / f'{num}.jpg').exists()]
            if not cand:
                print('!! sesi tidak ditemukan:', base)
                continue
            sid = min(cand)[1]
        lbl = Path(img).parent.parent / 'labels' / (Path(img).stem + '.txt')
        rows = []
        for line in (lbl.read_text().splitlines() if lbl.exists() else []):
            p = line.split()
            if len(p) == 5 and int(p[0]) in cmap:
                rows.append(f'{cmap[int(p[0])]} ' + ' '.join(p[1:]))
        key = (sid, num)
        if key not in items or len(rows) > len(items[key][1]):
            items[key] = (img, rows)

    test = set(a.test_sess.split(','))
    if PRIM.exists():
        shutil.rmtree(PRIM)
    stat = Counter()
    by_sess = {}
    for (sid, num), v in items.items():
        by_sess.setdefault(sid, []).append((num, v))
    for sid, lst in sorted(by_sess.items()):
        lst.sort()
        n_val = 0 if sid in test else max(1, round(len(lst) * a.val_frac))
        for k, (num, (img, rows)) in enumerate(lst):
            sp = 'test' if sid in test else ('val' if k >= len(lst) - n_val else 'train')
            d = PRIM / sp
            (d / 'images').mkdir(parents=True, exist_ok=True)
            (d / 'labels').mkdir(parents=True, exist_ok=True)
            name = f'{sid}_{num}'
            shutil.copy(img, d / 'images' / f'{name}.jpg')
            (d / 'labels' / f'{name}.txt').write_text('\n'.join(rows))
            stat[(sp, sid, 'pos' if rows else 'neg')] += 1
            for r in rows:
                stat[(sp, CLASSES[int(r.split()[0])])] += 1
    for sp in ('train', 'val', 'test'):
        print(sp, {k[1:]: v for k, v in sorted(stat.items()) if k[0] == sp})


def train(a):
    w = ROOT / 'runs' / RUN2 / 'weights' / 'last.pt'
    if a.resume and w.exists():
        return run(['train.py', '--resume', w])
    init = a.weights or ROOT / 'runs' / S1_RUN / 'weights' / 'best.pt'
    run(['train.py', '--img', 320, '--batch', a.batch, '--epochs', a.epochs, '--patience', 20,
         '--data', DATA2, '--hyp', ROOT / 'hyp_guardian.yaml', '--weights', init, '--workers', a.workers,
         *(['--cache', a.cache] if a.cache != 'none' else []),
         '--project', ROOT / 'runs', '--name', RUN2, '--exist-ok'])


def test():
    import onnxruntime as ort
    w = ROOT / 'runs' / RUN2 / 'weights' / 'best.pt'
    run(['val.py', '--weights', w, '--data', DATA2, '--img', 320, '--conf', 0.001, '--iou', 0.6,
         '--task', 'test', '--project', ROOT / 'runs', '--name', RUN2 + '_test', '--exist-ok'])
    run(['export.py', '--weights', w, '--include', 'onnx', '--img', 320, '--opset', 12, '--simplify'])
    onnx = w.with_suffix('.onnx')
    o = ort.InferenceSession(str(onnx)).get_outputs()[0]
    assert o.shape[-1] == 5 + len(CLASSES), o.shape
    final = ROOT / 'yolov5n_weapon_multi_s2.onnx'
    shutil.copy(onnx, final)
    print('OK ->', final, '| vision.names / vision.classes =', CLASSES)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', required=True, choices=['prepare', 'train', 'test'])
    ap.add_argument('--primary', default=str(PROJ / 'dataset_raw' / 'labeled_v2'), help='ekspor Roboflow YOLOv5')
    ap.add_argument('--raw', default=str(PROJ / 'dataset_raw' / 'dataset_raw'), help='folder sesi rekaman')
    ap.add_argument('--test-sess', default='S001,S002', help='sesi untuk test (tidak dilatih)')
    ap.add_argument('--val-frac', type=float, default=0.15)
    ap.add_argument('--oversample', type=int, default=1, help='ulangi data primer di train N kali')
    ap.add_argument('--weights', default='', help='bobot awal (default: best.pt tahap 1)')
    ap.add_argument('--epochs', type=int, default=80)
    ap.add_argument('--batch', type=int, default=32)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--cache', default='none', choices=['none', 'ram', 'disk'])  # ram aman di Linux/Kaggle
    ap.add_argument('--prepared', default='', help='folder primary/ (train/val/test) yang sudah disiapkan')
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()
    {'prepare': lambda: prepare(a), 'train': lambda: train(a), 'test': test}[a.stage]()
