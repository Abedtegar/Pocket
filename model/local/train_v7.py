"""Training v7: kelas [gunting, pisau] dari 3 sumber:

1. v5 "senjata tajam" v1 (S003, S004, S006, S007, S008): hanya gunting; gambar berpisau dibuang utuh.
2. sajam v3 manual, versi bersih (S009, S010): gunting + pisau (140 frame kandidat label-terlewat sudah dibuang).
3. Sekunder Roboflow (train_v5.SECONDARY): gunting + pisau + hard negative, tanpa cutter.

Split per sesi. Default = run EVALUASI: test = S004 + S008 (gunting) + S009 (pisau, sesi pisau yang tidak dilatih);
val = 15% frame terakhir tiap sesi latih. Mulai dari yolov5n.pt (bukan v6: v6 sudah melihat S009).
Run FINAL untuk Orange Pi (semua sesi dilatih):  --test-sess ""

Di laptop:
    .venv/Scripts/python train_v7.py --stage prepare        # -> work/primary_v7 + v7_upload.zip
Di server GPU (model/remote_train_v7.sh):
    python train_v7.py --stage build --prepared upload_v7/primary_v7
    python train_v7.py --stage train
    python train_v7.py --stage test
"""
import argparse, os, shutil, zipfile
from collections import Counter, defaultdict
from pathlib import Path

import yaml

import train_v5 as v5
import train_v6 as v6
from train_v5 import CLASSES, HERE, WORK, YOLO, run

PRIM = WORK / 'primary_v7'
SEC = v5.SEC = WORK / 'secondary_v7'      # v5.build_secondary menulis ke v5.SEC
DATA = WORK / 'data_v7.yaml'
RUN = 'gunting_pisau_v7'
PROJ = v5.proj_root()


def prepare(a):
    import cv2, numpy as np
    def thumb(p):
        g = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        return None if g is None else cv2.resize(g, (32, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
    sessions = v5.find_sessions(a.raw)
    cache = {}

    def thumb_match(img, num):                    # untuk ekspor v5 yang nama filenya tanpa awalan sesi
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

    items = v6.read_primary(a.v5, {'gunting'}, sessions, thumb_match)
    items.update(v6.read_primary(a.sajam, {'gunting', 'pisau'}, sessions, thumb_match))   # sajam menang

    by_sess = defaultdict(list)
    for (sid, num), v in items.items():
        by_sess[sid].append((int(num), num, v))
    test_sess = set(filter(None, a.test_sess.split(',')))
    if PRIM.exists():
        shutil.rmtree(PRIM, ignore_errors=True)   # Windows kadang mengunci folder kosong
        sisa = [p for p in PRIM.rglob('*') if p.is_file()]
        assert not sisa, f'file lama tidak bisa dihapus: {sisa[:3]}'
    stat = Counter()
    for sid, lst in sorted(by_sess.items()):
        lst.sort()
        n = len(lst)
        if sid in test_sess:
            sp_of = ['test'] * n
        else:
            nv = max(1, round(n * a.val_frac))
            sp_of = ['train'] * (n - nv) + ['val'] * nv
            for k in range(max(0, n - nv - a.gap), n - nv):   # jeda antara train dan val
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

    out = HERE / 'v7_upload.zip'
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in ('train_v7.py', 'train_v6.py', 'train_v5.py'):
            z.write(HERE / f, f)
        for p in PRIM.rglob('*'):
            if p.is_file() and not p.name.endswith('.cache'):
                z.write(p, Path('primary_v7') / p.relative_to(PRIM))
    print(f'-> {out} ({out.stat().st_size / 1e6:.1f} MB)')


def build(a):
    if a.prepared and Path(a.prepared).resolve() != PRIM.resolve():
        if PRIM.exists():
            shutil.rmtree(PRIM)
        shutil.copytree(a.prepared, PRIM)
    v5.download_missing()
    v5.build_secondary(a)
    sec = sorted(str(p) for p in (SEC / 'train' / 'images').iterdir())
    if a.sec_frac < 1:                            # uji pengaruh data sekunder: 0 = tanpa sekunder sama sekali
        import random
        sec = sorted(random.Random(0).sample(sec, int(len(sec) * a.sec_frac)))
    prim = sorted(str(p) for p in (PRIM / 'train' / 'images').iterdir())
    lbl = lambda p: PRIM / 'train' / 'labels' / (Path(p).stem + '.txt')
    pis = [p for p in prim if any(l.startswith('1 ') for l in lbl(p).read_text().splitlines())]
    # YOLOv5 membuang path ganda di daftar train (cache label berbentuk dict), jadi pengulangan harus berupa
    # salinan dengan nama berbeda. Hardlink bila bisa (tanpa makan disk), selain itu disalin.
    OS = WORK / 'oversample_v7'
    if OS.exists():
        shutil.rmtree(OS, ignore_errors=True)
    (OS / 'images').mkdir(parents=True, exist_ok=True)
    (OS / 'labels').mkdir(parents=True, exist_ok=True)

    def dup(paths, tag):
        out = []
        for p in map(Path, paths):
            d = OS / 'images' / f'{p.stem}_{tag}{p.suffix}'
            for s, t in ((p, d), (lbl(p), OS / 'labels' / f'{p.stem}_{tag}.txt')):
                try:
                    os.link(s, t)
                except OSError:
                    shutil.copy(s, t)
            out.append(str(d))
        return out
    extra = [x for r in range(1, a.oversample) for x in dup(prim, f'os{r}')]
    extra += [x for r in range(1, a.pisau_os) for x in dup(pis, f'pis{r}')]
    (WORK / 'train_v7.txt').write_text('\n'.join(sec + prim + extra) + '\n')
    # val hanya primer: best.pt dipilih berdasarkan tampilan kamera kacamata, bukan foto sekunder
    cfg = {'path': str(WORK), 'train': 'train_v7.txt',
           'val': str(PRIM / 'val' / 'images'),
           'nc': len(CLASSES), 'names': CLASSES}
    if (PRIM / 'test' / 'images').is_dir():
        cfg['test'] = str(PRIM / 'test' / 'images')
    yaml.safe_dump(cfg, open(DATA, 'w'), sort_keys=False)
    hyp = yaml.safe_load(open(YOLO / 'data/hyps/hyp.scratch-low.yaml'))
    hyp.update(hsv_h=0.02, hsv_s=0.8, hsv_v=0.5, scale=0.6, degrees=5.0, fliplr=0.5, mixup=0.05)
    yaml.safe_dump(hyp, open(WORK / 'hyp_v7.yaml', 'w'))
    print(f'train: {len(sec)} sekunder + {len(prim)} primer x{a.oversample} (+{len(pis)} berpisau x{a.pisau_os}) -> {DATA}')


def train(a):
    last = WORK / 'runs' / RUN / 'weights' / 'last.pt'
    if a.resume and last.exists():
        return run(['train.py', '--resume', last])
    run(['train.py', '--img', 320, '--batch', a.batch, '--epochs', a.epochs, '--patience', 30,
         '--data', DATA, '--hyp', WORK / 'hyp_v7.yaml', '--weights', a.weights, '--workers', a.workers,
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
    final = WORK / 'yolov5n_gunting_pisau_v7.onnx'
    shutil.copy(onnx, final)
    print('OK ->', final, '| vision.names / vision.classes =', CLASSES)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', required=True, choices=['prepare', 'build', 'train', 'test'])
    ap.add_argument('--v5', default=str(HERE.parent / 'senjata tajam.v1-gunting-pisau.yolov5pytorch.zip'),
                    help='ekspor Roboflow v5 (hanya gunting dipakai)')
    ap.add_argument('--sajam', default=str(HERE.parent / 'sajam.v3-manual-aurel-bersih.yolov5pytorch.zip'),
                    help='ekspor Roboflow sajam (S009, S010)')
    ap.add_argument('--raw', default=str(PROJ / 'dataset_raw'), help='folder sesi rekaman (meta.json)')
    ap.add_argument('--test-sess', default='S004,S008,S009', help='sesi utuh untuk test; "" = run final, semua dilatih')
    ap.add_argument('--val-frac', type=float, default=0.15)
    ap.add_argument('--gap', type=int, default=5, help='frame dibuang antara blok train dan val')
    ap.add_argument('--prepared', default='', help='folder primary_v7 hasil prepare (di server)')
    ap.add_argument('--neg-ratio', type=float, default=0.5, help='negatif sekunder = rasio x gambar positif sekunder')
    ap.add_argument('--sec-frac', type=float, default=1.0, help='porsi data sekunder di train (0 = tanpa sekunder)')
    ap.add_argument('--oversample', type=int, default=1, help='ulangi data primer di train N kali')
    ap.add_argument('--pisau-os', type=int, default=2, help='gambar primer berpisau diulang total N kali di train')
    ap.add_argument('--weights', default='yolov5n.pt')
    ap.add_argument('--epochs', type=int, default=150)
    ap.add_argument('--batch', type=int, default=64)
    ap.add_argument('--workers', type=int, default=min(8, os.cpu_count() or 2))
    ap.add_argument('--cache', default='none', choices=['none', 'ram', 'disk'])
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()
    {'prepare': prepare, 'build': build, 'train': train, 'test': test}[a.stage](a)
