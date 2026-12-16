"""Training v3: gunting dari rekaman kacamata sendiri (Roboflow teenguardian v3) + pisau dari data sekunder.

Kelas model: CLASSES = ['pisau', 'gunting'].
- Primer (v3): label gunting & pisau dipakai, `orang` diabaikan. Split per sesi (bukan per frame).
- Sekunder: HANYA gambar pisau (knife-detection, objects_new3). Gambar yang berisi gunting/kelas senjata lain
  dibuang seluruhnya (bukan cuma kotaknya), agar tidak mengajari model bahwa gunting = latar.

Di laptop (butuh rekaman mentah untuk menentukan sesi):
    .venv/Scripts/python train_v3.py --stage prepare        # -> work/primary_v3 + v3_upload.zip
Di server GPU (lihat model/remote_train_v3.sh):
    python train_v3.py --stage build                        # pisau sekunder + data_v3.yaml
    python train_v3.py --stage train
    python train_v3.py --stage test                         # test sesi primer + ekspor ONNX
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, time, zipfile
from collections import Counter
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
WORK = HERE / 'work'
RAW = WORK / 'raw'
PRIM = WORK / 'primary_v3'
SEC = WORK / 'secondary_pisau'
YOLO = HERE / 'yolov5'
DATA = WORK / 'data_v3.yaml'
RUN = 'pisau_gunting_v3'
CLASSES = ['pisau', 'gunting']
PRIM_MAP = {'gunting': 'gunting', 'pisau': 'pisau'}            # nama kelas Roboflow v3 -> kelas kita
# dataset sekunder pisau; nama kelas lain yang termasuk senjata/target -> gambar dibuang
SECONDARY = [
    dict(workspace='mbb-hrfxf', project='knife-detection-3wp7q', version=2, dir='d2_knife-detection-3wp7q'),
    dict(workspace='scissors1', project='objects_new3_project-3', version=1, dir='d6_objects_new3_project-3'),
]
KNIFE = {'knife', 'knives', 'pisau'}
REJECT = {'scissors', 'scissor', 'gunting', 'machete', 'sickle', 'celurit', 'parang', 'golok', 'cutter'}


def proj_root():
    p = HERE.parents
    return p[1] if len(p) > 1 else p[-1]


def names_of(yml):
    n = yaml.safe_load(open(yml, encoding='utf-8'))['names']
    return [str(n[k]) for k in sorted(n)] if isinstance(n, dict) else [str(x) for x in n]


# ---------------------------------------------------------------- prepare (laptop)
def find_sessions(raw_root):
    """session_id -> folder, dari meta.json di bawah raw_root (rekursif). Bila ada salinan dengan id sama,
    dipilih yang total ukuran frame-nya terbesar (salinan yang terpotong/rusak lebih kecil)."""
    best = {}
    for meta in sorted(glob.glob(f'{raw_root}/**/meta.json', recursive=True)):
        d = Path(meta).parent
        size = sum(f.stat().st_size for f in (d / 'frames').glob('*.jpg'))
        sid = json.load(open(meta, encoding='utf-8')).get('session_id')
        if sid and size and size > best.get(sid, (0, None))[0]:
            best[sid] = (size, d)
    return {k: v[1] for k, v in best.items()}


def prepare(a):
    import cv2, numpy as np
    def thumb(p):
        g = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        return None if g is None else cv2.resize(g, (32, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
    src = Path(a.primary)
    if src.suffix == '.zip':
        dst = src.with_suffix('')
        if not dst.exists():
            zipfile.ZipFile(src).extractall(dst)
        src = dst
    names = names_of(src / 'data.yaml')
    cmap = {i: CLASSES.index(PRIM_MAP[n.lower()]) for i, n in enumerate(names) if n.lower() in PRIM_MAP}
    print('kelas primer:', {names[i]: CLASSES[c] for i, c in cmap.items()},
          'diabaikan:', [n for i, n in enumerate(names) if i not in cmap])
    sessions = find_sessions(a.raw)
    print('sesi rekaman:', {k: str(v) for k, v in sessions.items()})

    items = {}
    for img in glob.glob(f'{src}/*/images/*'):
        base = Path(img).name
        m = re.match(r'(S\d+)_(\d+)_', base)
        if m:
            sid, num = m.groups()
        else:
            num = base.split('_')[0]
            im = thumb(img)
            cand = []
            for s, p in sessions.items():
                t = thumb(p / 'frames' / f'{num}.jpg') if (p / 'frames' / f'{num}.jpg').exists() else None
                if t is not None and im is not None:
                    cand.append((float(np.abs(t - im).mean()), s))
            cand.sort()
            if not cand or cand[0][0] > 5:
                print('!! sesi tidak ditemukan, dilewati:', base)
                continue
            sid = cand[0][1]
        lbl = Path(img).parent.parent / 'labels' / (Path(img).stem + '.txt')
        rows = [f'{cmap[int(p[0])]} ' + ' '.join(p[1:5])
                for p in (l.split() for l in (lbl.read_text().splitlines() if lbl.exists() else []))
                if len(p) >= 5 and int(p[0]) in cmap]
        key = (sid, num)
        if key not in items or len(rows) > len(items[key][1]):
            items[key] = (img, rows)

    test = set(a.test_sess.split(','))
    if PRIM.exists():
        shutil.rmtree(PRIM)
    by_sess, stat = {}, Counter()
    for (sid, num), v in items.items():
        by_sess.setdefault(sid, []).append((num, v))
    for sid, lst in sorted(by_sess.items()):
        lst.sort()
        n_val = 0 if sid in test else max(1, round(len(lst) * a.val_frac))
        for k, (num, (img, rows)) in enumerate(lst):
            sp = 'test' if sid in test else ('val' if k >= len(lst) - n_val else 'train')
            for sub in ('images', 'labels'):
                (PRIM / sp / sub).mkdir(parents=True, exist_ok=True)
            shutil.copy(img, PRIM / sp / 'images' / f'{sid}_{num}.jpg')
            (PRIM / sp / 'labels' / f'{sid}_{num}.txt').write_text('\n'.join(rows))
            stat[(sp, sid)] += 1
            for r in rows:
                stat[(sp, CLASSES[int(r.split()[0])])] += 1
    for sp in ('train', 'val', 'test'):
        print(f'{sp:5}', {k[1]: v for k, v in sorted(stat.items()) if k[0] == sp})

    out = HERE / 'v3_upload.zip'
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(HERE / 'train_v3.py', 'train_v3.py')
        for p in PRIM.rglob('*'):
            if p.is_file() and not p.name.endswith('.cache'):
                z.write(p, Path('primary_v3') / p.relative_to(PRIM))
    print(f'-> {out} ({out.stat().st_size / 1e6:.1f} MB)')


# ---------------------------------------------------------------- build (server)
def download_missing():
    todo = [d for d in SECONDARY if not (RAW / d['dir']).is_dir()]
    if not todo:
        return
    from roboflow import Roboflow
    key = os.environ.get('ROBOFLOW_API_KEY') or sys.exit('ROBOFLOW_API_KEY belum diisi')
    rf = Roboflow(api_key=key)
    for d in todo:
        loc = RAW / d['dir']
        for attempt in range(4):
            try:
                rf.workspace(d['workspace']).project(d['project']).version(d['version']).download(
                    'yolov5', location=str(loc))
                break
            except RuntimeError as e:
                shutil.rmtree(loc, ignore_errors=True)
                if attempt == 3:
                    raise
                print(f"!! {d['project']}: {e} -> coba lagi", flush=True)
                time.sleep(15 * (attempt + 1))


def build(a):
    if a.prepared:
        if PRIM.exists():
            shutil.rmtree(PRIM)
        shutil.copytree(a.prepared, PRIM)
    download_missing()
    if SEC.exists():
        shutil.rmtree(SEC)
    stat = Counter()
    for d in SECONDARY:
        ddir = RAW / d['dir']
        names = [n.lower().strip() for n in names_of(ddir / 'data.yaml')]
        knife = {i for i, n in enumerate(names) if n in KNIFE}
        reject = {i for i, n in enumerate(names) if n in REJECT}
        for src, dst in (('train', 'train'), ('valid', 'val'), ('test', 'val')):
            for img in glob.glob(f'{ddir}/{src}/images/*'):
                lbl = ddir / src / 'labels' / (Path(img).stem + '.txt')
                rows, bad = [], False
                for line in (lbl.read_text().splitlines() if lbl.exists() else []):
                    p = line.split()
                    if len(p) < 5:
                        continue
                    c = int(float(p[0]))
                    if c in reject:
                        bad = True
                        break
                    if c in knife:
                        v = list(map(float, p[1:]))
                        if len(v) > 4:                               # poligon -> kotak
                            xs, ys = v[0::2], v[1::2]
                            v = [(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2,
                                 max(xs) - min(xs), max(ys) - min(ys)]
                        rows.append('0 ' + ' '.join(f'{x:.6f}' for x in v))
                if bad:
                    stat[('buang_gunting_dll', dst)] += 1
                    continue
                for sub in ('images', 'labels'):
                    (SEC / dst / sub).mkdir(parents=True, exist_ok=True)
                name = f"{d['dir'][:2]}_{Path(img).stem}"
                shutil.copy(img, SEC / dst / 'images' / (name + Path(img).suffix))
                (SEC / dst / 'labels' / f'{name}.txt').write_text('\n'.join(rows))
                stat[('pisau' if rows else 'negatif', dst)] += 1
    print('sekunder:', dict(sorted(stat.items())))

    sec = sorted(str(p) for p in (SEC / 'train' / 'images').iterdir())
    prim = sorted(str(p) for p in (PRIM / 'train' / 'images').iterdir())
    (WORK / 'train_v3.txt').write_text('\n'.join(sec + prim * a.oversample) + '\n')
    yaml.safe_dump({'path': str(WORK), 'train': 'train_v3.txt',
                    'val': [str(SEC / 'val' / 'images'), str(PRIM / 'val' / 'images')],
                    'test': str(PRIM / 'test' / 'images'),
                    'nc': len(CLASSES), 'names': CLASSES}, open(DATA, 'w'), sort_keys=False)
    hyp = yaml.safe_load(open(YOLO / 'data/hyps/hyp.scratch-low.yaml'))
    hyp.update(hsv_h=0.02, hsv_s=0.8, hsv_v=0.5, scale=0.6, degrees=5.0, fliplr=0.5, mixup=0.05)
    yaml.safe_dump(hyp, open(WORK / 'hyp_v3.yaml', 'w'))
    print(f'train: {len(sec)} sekunder pisau + {len(prim)} primer x{a.oversample} -> {DATA}')


# ---------------------------------------------------------------- train / test
def run(args):
    print('>', ' '.join(map(str, args)), flush=True)
    subprocess.run([sys.executable, *map(str, args)], cwd=YOLO, check=True)


def train(a):
    last = WORK / 'runs' / RUN / 'weights' / 'last.pt'
    if a.resume and last.exists():
        return run(['train.py', '--resume', last])
    run(['train.py', '--img', 320, '--batch', a.batch, '--epochs', a.epochs, '--patience', 30,
         '--data', DATA, '--hyp', WORK / 'hyp_v3.yaml', '--weights', a.weights, '--workers', a.workers,
         *(['--cache', a.cache] if a.cache != 'none' else []),
         '--project', WORK / 'runs', '--name', RUN, '--exist-ok'])


def test():
    import onnxruntime as ort
    w = WORK / 'runs' / RUN / 'weights' / 'best.pt'
    run(['val.py', '--weights', w, '--data', DATA, '--img', 320, '--conf', 0.001, '--iou', 0.6,
         '--task', 'test', '--project', WORK / 'runs', '--name', RUN + '_test', '--exist-ok'])
    run(['export.py', '--weights', w, '--include', 'onnx', '--img', 320, '--opset', 12, '--simplify'])
    onnx = w.with_suffix('.onnx')
    o = ort.InferenceSession(str(onnx)).get_outputs()[0]
    assert o.shape[-1] == 5 + len(CLASSES), o.shape
    final = WORK / 'yolov5n_pisau_gunting.onnx'
    shutil.copy(onnx, final)
    print('OK ->', final, '| vision.names / vision.classes =', CLASSES)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', required=True, choices=['prepare', 'build', 'train', 'test'])
    ap.add_argument('--primary', default=str(proj_root() / 'teenguardian.v3-v3-gunting-aja.yolov5pytorch.zip'),
                    help='ekspor Roboflow v3 (zip atau folder)')
    ap.add_argument('--raw', default=str(proj_root() / 'dataset_raw'), help='folder berisi sesi rekaman (meta.json)')
    ap.add_argument('--test-sess', default='S001,S002,S004', help='sesi primer untuk test (tidak dilatih)')
    ap.add_argument('--val-frac', type=float, default=0.15)
    ap.add_argument('--prepared', default='', help='folder primary_v3 hasil prepare (di server)')
    ap.add_argument('--oversample', type=int, default=2, help='ulangi data primer di train N kali')
    ap.add_argument('--weights', default='yolov5n.pt')
    ap.add_argument('--epochs', type=int, default=150)
    ap.add_argument('--batch', type=int, default=64)
    ap.add_argument('--workers', type=int, default=min(8, os.cpu_count() or 2))
    ap.add_argument('--cache', default='none', choices=['none', 'ram', 'disk'])
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()
    {'prepare': prepare, 'build': build, 'train': train, 'test': lambda _: test()}[a.stage](a)
