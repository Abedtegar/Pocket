"""Training v6: kelas [gunting, pisau] = rekaman sendiri (v5 TANPA pisau + sajam v6/S009) + data sekunder.

- Primer v5 ("senjata tajam" v1, S003/S004/S006/S007/S008): hanya label gunting. Gambar yang punya kotak pisau
  DIBUANG seluruhnya (kalau cuma kotaknya dihapus, pisau yang terlihat diajarkan sebagai latar).
- Primer v6 ("sajam" v6 = S009, label hasil koreksi auto-label): gunting + pisau.
- Sekunder: sama dengan v5 (train_v5.build_secondary): gunting & pisau publik + hard negative, tanpa cutter.
- Split per sesi: --test-sess utuh ke test. Sesi di --block (default S009, satu-satunya sumber pisau primer):
  blok waktu --block-test ke test, --val-frac terakhir ke val, --gap frame di sekitar tiap blok dibuang.

Di laptop:
    .venv/Scripts/python train_v6.py --stage prepare        # -> work/primary_v6 + v6_upload.zip
Di server GPU (model/remote_train_v6.sh):
    python train_v6.py --stage build --prepared upload_v6/primary_v6
    python train_v6.py --stage train
    python train_v6.py --stage test
"""
import argparse, glob, os, re, shutil, sys, zipfile
from collections import Counter, defaultdict
from pathlib import Path

import yaml

import train_v5 as v5
from train_v5 import CLASSES, HERE, WORK, YOLO, run

PRIM = WORK / 'primary_v6'
SEC = v5.SEC = WORK / 'secondary_v6'      # folder sendiri (v5.build_secondary menulis ke v5.SEC)
DATA = WORK / 'data_v6.yaml'
RUN = 'gunting_pisau_v6'
PROJ = v5.proj_root()


def read_primary(src, keep, sessions, thumb_match):
    """-> {(sid, num): (img, rows)}; gambar dengan kelas di luar `keep` dibuang seluruhnya."""
    src = Path(src)
    if src.suffix == '.zip':
        dst = WORK / src.stem.replace(' ', '_')
        if not dst.exists():
            zipfile.ZipFile(src).extractall(dst)
        src = dst
    names = v5.names_of(src / 'data.yaml')
    cmap = {i: v5.cls_of(n) for i, n in enumerate(names) if v5.cls_of(n) is not None}
    items, stat = {}, Counter()
    for img in sorted(glob.glob(f'{src}/*/images/*')):
        base = Path(img).name
        m = re.match(r'(S\d+)_(\d+)_', base)
        if m:
            sid, num = m.groups()
        else:
            num = base.split('_')[0]
            sid = thumb_match(img, num)
            if sid is None:
                stat['tidak_cocok_sesi'] += 1
                continue
        lbl = Path(img).parent.parent / 'labels' / (Path(img).stem + '.txt')
        parts = [p for p in (l.split() for l in (lbl.read_text().splitlines() if lbl.exists() else [])) if len(p) >= 5]
        cls = [cmap.get(int(float(p[0]))) for p in parts]
        if any(c is not None and CLASSES[c] not in keep for c in cls):
            stat['dibuang_ada_' + '/'.join(sorted({CLASSES[c] for c in cls if c is not None} - set(keep)))] += 1
            continue
        rows = [v5.box(p, c) for p, c in zip(parts, cls) if c is not None]
        key = (sid, num)
        if key not in items or len(rows) > len(items[key][1]):
            items[key] = (img, rows)
    print(f'{src.name}: {len(items)} frame dipakai, {dict(stat)}')
    return items


def prepare(a):
    import cv2, numpy as np
    def thumb(p):
        g = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        return None if g is None else cv2.resize(g, (32, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
    sessions = v5.find_sessions(a.raw)
    cache = {}

    def thumb_match(img, num):
        im = thumb(img)
        cand = []
        for s, p in sessions.items():
            if (s, num) not in cache:
                f = p / 'frames' / f'{num}.jpg'
                cache[(s, num)] = thumb(f) if f.exists() else None
            if im is not None and cache[(s, num)] is not None:
                cand.append((float(np.abs(cache[(s, num)] - im).mean()), s))
        cand.sort()
        return cand[0][1] if cand and cand[0][0] <= 5 else None

    items = read_primary(a.v5, {'gunting'}, sessions, thumb_match)
    items.update(read_primary(a.v6, {'gunting', 'pisau'}, sessions, thumb_match))   # v6 menang bila frame sama

    by_sess = defaultdict(list)
    for (sid, num), v in items.items():
        by_sess[sid].append((int(num), num, v))
    test_sess = set(filter(None, a.test_sess.split(',')))
    block = set(filter(None, a.block.split(',')))
    t0, t1 = (float(x) for x in a.block_test.split('-'))
    if PRIM.exists():
        shutil.rmtree(PRIM)
    stat = Counter()
    for sid, lst in sorted(by_sess.items()):
        lst.sort()
        n = len(lst)
        sp_of = ['train'] * n
        if sid in test_sess:
            sp_of = ['test'] * n
        else:
            nv = max(1, round(n * a.val_frac))
            for k in range(n - nv, n):
                sp_of[k] = 'val'
            for k in range(max(0, n - nv - a.gap), n - nv):
                sp_of[k] = None
            if sid in block:
                lo, hi = round(n * t0), round(n * t1)
                for k in range(lo, hi):
                    sp_of[k] = 'test'
                for k in [*range(max(0, lo - a.gap), lo), *range(hi, min(n, hi + a.gap))]:
                    if sp_of[k] == 'train':
                        sp_of[k] = None
        for (_, num, (img, rows)), sp in zip(lst, sp_of):
            if sp is None:
                stat[('jeda', sid)] += 1
                continue
            for sub in ('images', 'labels'):
                (PRIM / sp / sub).mkdir(parents=True, exist_ok=True)
            shutil.copy(img, PRIM / sp / 'images' / f'{sid}_{num}.jpg')
            (PRIM / sp / 'labels' / f'{sid}_{num}.txt').write_text('\n'.join(rows))
            stat[(sp, sid)] += 1
            stat[(sp, 'gambar')] += 1
            for r in rows:
                stat[(sp, CLASSES[int(r.split()[0])])] += 1
    for sp in ('train', 'val', 'test', 'jeda'):
        print(f'{sp:5}', {k[1]: v for k, v in sorted(stat.items()) if k[0] == sp})

    out = HERE / 'v6_upload.zip'
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(HERE / 'train_v6.py', 'train_v6.py')
        z.write(HERE / 'train_v5.py', 'train_v5.py')
        for p in PRIM.rglob('*'):
            if p.is_file() and not p.name.endswith('.cache'):
                z.write(p, Path('primary_v6') / p.relative_to(PRIM))
    print(f'-> {out} ({out.stat().st_size / 1e6:.1f} MB)')


def build(a):
    if a.prepared and Path(a.prepared).resolve() != PRIM.resolve():
        if PRIM.exists():
            shutil.rmtree(PRIM)
        shutil.copytree(a.prepared, PRIM)
    v5.download_missing()
    v5.build_secondary(a)
    sec = sorted(str(p) for p in (SEC / 'train' / 'images').iterdir())
    prim = sorted(str(p) for p in (PRIM / 'train' / 'images').iterdir())
    lbl = lambda p: PRIM / 'train' / 'labels' / (Path(p).stem + '.txt')
    pis = [p for p in prim if any(l.startswith('1 ') for l in lbl(p).read_text().splitlines())]
    (WORK / 'train_v6.txt').write_text('\n'.join(sec + prim * a.oversample + pis * (a.pisau_os - 1)) + '\n')
    print(f'gambar primer berpisau: {len(pis)} x{a.pisau_os}')
    cfg = {'path': str(WORK), 'train': 'train_v6.txt',
           'val': [str(SEC / 'val' / 'images'), str(PRIM / 'val' / 'images')],
           'nc': len(CLASSES), 'names': CLASSES}
    if (PRIM / 'test' / 'images').is_dir():
        cfg['test'] = str(PRIM / 'test' / 'images')
    yaml.safe_dump(cfg, open(DATA, 'w'), sort_keys=False)
    hyp = yaml.safe_load(open(YOLO / 'data/hyps/hyp.scratch-low.yaml'))
    hyp.update(hsv_h=0.02, hsv_s=0.8, hsv_v=0.5, scale=0.6, degrees=5.0, fliplr=0.5, mixup=0.05)
    yaml.safe_dump(hyp, open(WORK / 'hyp_v6.yaml', 'w'))
    print(f'train: {len(sec)} sekunder + {len(prim)} primer x{a.oversample} -> {DATA}')


def train(a):
    last = WORK / 'runs' / RUN / 'weights' / 'last.pt'
    if a.resume and last.exists():
        return run(['train.py', '--resume', last])
    run(['train.py', '--img', 320, '--batch', a.batch, '--epochs', a.epochs, '--patience', 30,
         '--data', DATA, '--hyp', WORK / 'hyp_v6.yaml', '--weights', a.weights, '--workers', a.workers,
         *(['--cache', a.cache] if a.cache != 'none' else []),
         '--project', WORK / 'runs', '--name', RUN, '--exist-ok'])


def test(a):
    import onnxruntime as ort
    w = WORK / 'runs' / RUN / 'weights' / 'best.pt'
    if 'test' in yaml.safe_load(open(DATA)):
        run(['val.py', '--weights', w, '--data', DATA, '--img', 320, '--conf', 0.001, '--iou', 0.6,
             '--task', 'test', '--project', WORK / 'runs', '--name', RUN + '_test', '--exist-ok'])
    run(['export.py', '--weights', w, '--include', 'onnx', '--img', 320, '--opset', 12, '--simplify'])
    onnx = w.with_suffix('.onnx')
    o = ort.InferenceSession(str(onnx)).get_outputs()[0]
    assert o.shape[-1] == 5 + len(CLASSES), o.shape
    final = WORK / 'yolov5n_gunting_pisau_v6.onnx'
    shutil.copy(onnx, final)
    print('OK ->', final, '| vision.names / vision.classes =', CLASSES)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', required=True, choices=['prepare', 'build', 'train', 'test'])
    ap.add_argument('--v5', default=str(HERE.parent / 'senjata tajam.v1-gunting-pisau.yolov5pytorch.zip'),
                    help='ekspor Roboflow v5 (hanya gunting dipakai)')
    ap.add_argument('--v6', default=str(PROJ / 'sajam.v1-v6.yolov5pytorch.zip'), help='ekspor Roboflow v6 (S009)')
    ap.add_argument('--raw', default=str(PROJ / 'dataset_raw'), help='folder sesi rekaman (meta.json)')
    ap.add_argument('--test-sess', default='S004,S008', help='sesi utuh untuk test; "" = tidak ada')
    ap.add_argument('--block', default='S009', help='sesi yang test-nya berupa blok waktu')
    ap.add_argument('--block-test', default='0.70-0.80', help='rentang (fraksi urutan frame) blok test')
    ap.add_argument('--val-frac', type=float, default=0.15)
    ap.add_argument('--gap', type=int, default=5, help='frame dibuang di sekitar blok val/test')
    ap.add_argument('--prepared', default='', help='folder primary_v6 hasil prepare (di server)')
    ap.add_argument('--neg-ratio', type=float, default=0.5, help='negatif sekunder = rasio x gambar positif sekunder')
    ap.add_argument('--oversample', type=int, default=1, help='ulangi data primer di train N kali')
    ap.add_argument('--pisau-os', type=int, default=3, help='gambar primer berpisau diulang total N kali di train')
    ap.add_argument('--weights', default='yolov5n.pt')
    ap.add_argument('--epochs', type=int, default=150)
    ap.add_argument('--batch', type=int, default=64)
    ap.add_argument('--workers', type=int, default=min(8, os.cpu_count() or 2))
    ap.add_argument('--cache', default='none', choices=['none', 'ram', 'disk'])
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()
    {'prepare': prepare, 'build': build, 'train': train, 'test': test}[a.stage](a)
