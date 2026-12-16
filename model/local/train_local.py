"""Versi lokal train_multiclass.ipynb (Windows/Linux, GPU NVIDIA).

    cd model/local
    set ROBOFLOW_API_KEY=...        (atau tulis ROBOFLOW_API_KEY=... di model/local/.env)
    .venv/Scripts/python train_local.py --stage all --epochs 150

Tahap: download -> merge -> train -> export (bisa dipilih dengan --stage).
Hasil di model/local/work/ (dataset_s1, runs, yolov5n_weapon_multi.onnx).
Negatif COCO (sel 3b notebook) belum diikutkan di versi lokal: fiftyone berat di Windows.
"""
import argparse, glob, os, random, shutil, subprocess, sys, time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE / 'work'
RAW = ROOT / 'raw'
OUT = ROOT / 'dataset_s1'
YOLO = HERE / 'yolov5'
RUN_NAME = 'weapon_v5n_s1_multi'

# --- sama dengan sel 2 / 2b notebook ---
DATASETS = [
    dict(workspace='research-joczo',  project='scissors-laii6',          version=1, map={'scissors - v1 2022-08-22 11-13am': 'gunting'}),
    dict(workspace='sabbir-lpyav',    project='machete',                 version=1, map={'14': 'parang_golok'}),
    dict(workspace='mbb-hrfxf',       project='knife-detection-3wp7q',   version=2),
    dict(workspace='a-fadfk',         project='machete-celurit',         version=1),
    dict(workspace='project-wxakk',   project='scissor-chair-detection', version=1),
    dict(workspace='dinuo-bob',       project='scissors-oiawb',          version=6),
    dict(workspace='scissors1',       project='objects_new3_project-3',  version=1, group='objects'),
    dict(workspace='scissors1',       project='objects_all_project-3',   version=1, group='objects'),
    dict(workspace='alexander-gros',  project='bat-piuub',               version=1),
]
CLASSES = ['pisau', 'celurit', 'parang_golok', 'gunting', 'tongkat_pemukul']
SYN = {
    'knife': 'pisau', 'knives': 'pisau', 'pisau': 'pisau',
    'scissors': 'gunting', 'scissor': 'gunting', 'gunting': 'gunting',
    'machete': 'parang_golok', 'parang': 'parang_golok', 'golok': 'parang_golok', 'parang_golok': 'parang_golok',
    'sickle': 'celurit', 'celurit': 'celurit', 'sabit': 'celurit',
    'bat': 'tongkat_pemukul', 'baseball bat': 'tongkat_pemukul', 'baseball_bat': 'tongkat_pemukul', 'baton': 'tongkat_pemukul',
    'tongkat': 'tongkat_pemukul',
}


def api_key():
    k = os.environ.get('ROBOFLOW_API_KEY')
    env = HERE / '.env'
    if not k and env.exists():
        for line in env.read_text().splitlines():
            if line.strip().startswith('ROBOFLOW_API_KEY='):
                k = line.split('=', 1)[1].strip().strip('"\'')
    if not k:
        sys.exit('ROBOFLOW_API_KEY belum diisi (env var atau model/local/.env)')
    return k


def download():
    from roboflow import Roboflow
    rf = Roboflow(api_key=api_key())
    RAW.mkdir(parents=True, exist_ok=True)
    for i, d in enumerate(DATASETS):
        loc = RAW / f"d{i}_{d['project']}"
        for attempt in range(4):                  # Roboflow kadang membalas "Internal Error" sesaat
            if loc.is_dir():
                break
            try:
                rf.workspace(d['workspace']).project(d['project']).version(d['version']).download(
                    'yolov5', location=str(loc))
            except RuntimeError as e:
                shutil.rmtree(loc, ignore_errors=True)
                if attempt == 3:
                    raise
                print(f"!! {d['project']}: {e} -> coba lagi dalam {15 * (attempt + 1)} s", flush=True)
                time.sleep(15 * (attempt + 1))


def names_of(ds_dir):
    n = yaml.safe_load(open(f'{ds_dir}/data.yaml', encoding='utf-8'))['names']
    return [str(n[k]) for k in sorted(n)] if isinstance(n, dict) else [str(x) for x in n]


def label_ok(line, cmap):
    p = line.split()
    return len(p) >= 5 and int(float(p[0])) in cmap


def convert_line(parts):
    vals = list(map(float, parts[1:]))
    if len(vals) == 4:
        return vals
    xs, ys = vals[0::2], vals[1::2]          # poligon -> kotak
    x1, x2, y1, y2 = min(xs), max(xs), min(ys), max(ys)
    return [(x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1]


def check_map():
    """Sel 2b: pemetaan kelas + pilih satu dataset per group."""
    bad = False
    for i, d in enumerate(DATASETS):
        d['dir'] = RAW / f"d{i}_{d['project']}"
        y = yaml.safe_load(open(d['dir'] / 'data.yaml', encoding='utf-8'))
        names = names_of(d['dir'])
        table = {**SYN, **{k.lower(): v for k, v in d.get('map', {}).items()}}
        cmap = {k: CLASSES.index(table[n.lower().strip()])
                for k, n in enumerate(names) if n.lower().strip() in table}
        d['cmap'] = cmap
        n_img = n_box = 0
        for sp in ('train', 'valid', 'test'):
            for f in glob.glob(f"{d['dir']}/{sp}/labels/*.txt"):
                hit = [l for l in open(f).read().splitlines() if label_ok(l, cmap)]
                n_img += bool(hit)
                n_box += len(hit)
        d['n_img'], d['n_box'] = n_img, n_box
        lic = (y.get('roboflow') or {}).get('license', '?')
        status = 'OK' if cmap else '!! tidak ada kelas terpetakan'
        bad |= not cmap
        print(f"d{i} {d['project']} | lisensi={lic}\n   kelas asli={names}\n"
              f"   dipakai={[(names[k], CLASSES[c]) for k, c in cmap.items()]}"
              f"  dibuang={[n for k, n in enumerate(names) if k not in cmap]}\n"
              f"   gambar positif={n_img}  kotak={n_box}  {status}")
    groups = {}
    for d in DATASETS:
        if d.get('group'):
            groups.setdefault(d['group'], []).append(d)
    for g, ds in groups.items():
        best = max(ds, key=lambda x: x['n_box'])
        for d in ds:
            d['skip'] = d is not best
        print(f"group '{g}': dipakai {best['project']} ({best['n_box']} kotak)")
    if bad:
        sys.exit('Ada dataset tanpa kelas terpetakan; tambahkan ke SYN atau map=.')


def merge():
    check_map()
    if OUT.exists():
        shutil.rmtree(OUT)
    for s in ('train', 'val'):
        (OUT / s / 'images').mkdir(parents=True)
        (OUT / s / 'labels').mkdir(parents=True)
    stats, box_train = {}, [0] * len(CLASSES)
    for i, d in enumerate(DATASETS):
        if d.get('skip'):
            continue
        cmap = d['cmap']
        for src, dst in (('train', 'train'), ('valid', 'val'), ('test', 'val')):
            for img in glob.glob(f"{d['dir']}/{src}/images/*"):
                stem = Path(img).stem
                lbl = d['dir'] / src / 'labels' / f'{stem}.txt'
                rows = []
                if lbl.exists():
                    for line in lbl.read_text().splitlines():
                        if label_ok(line, cmap):
                            p = line.split()
                            c = cmap[int(float(p[0]))]
                            rows.append(f'{c} ' + ' '.join(f'{v:.6f}' for v in convert_line(p)))
                            if dst == 'train':
                                box_train[c] += 1
                name = f'd{i}_{stem}'
                shutil.copy(img, OUT / dst / 'images' / (name + Path(img).suffix))
                (OUT / dst / 'labels' / f'{name}.txt').write_text('\n'.join(rows))
                key = (dst, 'pos' if rows else 'neg')
                stats[key] = stats.get(key, 0) + 1
    print(stats)
    print('kotak per kelas (train):', dict(zip(CLASSES, box_train)))
    yaml.safe_dump({'path': str(OUT), 'train': 'train/images', 'val': 'val/images',
                    'nc': len(CLASSES), 'names': CLASSES},
                   open(OUT / 'data.yaml', 'w'), sort_keys=False)
    hyp = yaml.safe_load(open(YOLO / 'data/hyps/hyp.scratch-low.yaml'))
    hyp.update(hsv_h=0.02, hsv_s=0.8, hsv_v=0.5, scale=0.6, degrees=5.0, fliplr=0.5, mixup=0.05)
    yaml.safe_dump(hyp, open(ROOT / 'hyp_guardian.yaml', 'w'))


def run(args):
    print('>', ' '.join(map(str, args)), flush=True)
    subprocess.run([sys.executable, *map(str, args)], cwd=YOLO, check=True)


def train(a):
    w = ROOT / 'runs' / RUN_NAME / 'weights' / 'last.pt'
    if a.resume and w.exists():
        return run(['train.py', '--resume', w])
    run(['train.py', '--img', 320, '--batch', a.batch, '--epochs', a.epochs, '--patience', 30,
         '--data', OUT / 'data.yaml', '--hyp', ROOT / 'hyp_guardian.yaml', '--weights', 'yolov5n.pt',
         *(['--cache', a.cache] if a.cache != 'none' else []), '--workers', a.workers,
         '--project', ROOT / 'runs', '--name', RUN_NAME, '--exist-ok'])


def export():
    import numpy as np, onnxruntime as ort
    w = ROOT / 'runs' / RUN_NAME / 'weights' / 'best.pt'
    run(['val.py', '--weights', w, '--data', OUT / 'data.yaml', '--img', 320,
         '--conf', 0.001, '--iou', 0.6, '--task', 'val'])
    run(['export.py', '--weights', w, '--include', 'onnx', '--img', 320, '--opset', 12, '--simplify'])
    onnx = w.with_suffix('.onnx')
    s = ort.InferenceSession(str(onnx))
    i, o = s.get_inputs()[0], s.get_outputs()[0]
    print(i.name, i.shape, '->', o.name, o.shape)
    assert list(i.shape) == [1, 3, 320, 320] and o.shape[-1] == 5 + len(CLASSES)
    s.run(None, {i.name: np.random.rand(1, 3, 320, 320).astype(np.float32)})
    final = ROOT / 'yolov5n_weapon_multi.onnx'
    shutil.copy(onnx, final)
    print('OK ->', final, '| vision.names / vision.classes =', CLASSES)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', default='all', choices=['all', 'download', 'merge', 'train', 'export'])
    ap.add_argument('--epochs', type=int, default=150)
    ap.add_argument('--batch', type=int, default=32)      # GTX 1650 4 GB
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--cache', default='none', choices=['none', 'ram', 'disk'])  # ram di Windows: tiap worker menyalin cache -> RAM/pagefile habis
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()
    random.seed(0)
    if a.stage in ('all', 'download'):
        download()
    if a.stage in ('all', 'merge'):
        merge()
    if a.stage in ('all', 'train'):
        train(a)
    if a.stage in ('all', 'export'):
        export()
