"""Training v4: SATU kelas `gunting` = rekaman kacamata sendiri (primary_v3) + gunting sekunder Roboflow.

- Primer: pakai work/primary_v3 hasil `train_v3.py --stage prepare` (split per sesi sama dengan v3, jadi hasil test
  bisa dibandingkan langsung). Label gunting -> kelas 0; kotak pisau dibuang, gambarnya tetap (jadi negatif).
- Sekunder positif: semua gambar berlabel gunting/scissors dari dataset di SECONDARY.
- Sekunder negatif (hard negative): gambar TANPA gunting dari dataset yang sama + knife-detection (pisau, palu, pulpen,
  sendok, garpu, cutter, kunci pas di tangan). Kotaknya dibuang. Jumlahnya dibatasi --neg-ratio x gambar positif
  sekunder, diambil merata per jenis benda agar palu (paling banyak) tidak mendominasi.

Di laptop:
    .venv/Scripts/python train_v4.py --stage pack           # -> v4_upload.zip (script + primary_v3)
Di server GPU (lihat model/remote_train_v4.sh):
    python train_v4.py --stage build --prepared upload_v4/primary_v3
    python train_v4.py --stage train
    python train_v4.py --stage test
"""
import argparse, glob, os, random, shutil, sys, time, zipfile
from collections import Counter, defaultdict
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
WORK = HERE / 'work'
RAW = WORK / 'raw'
PRIM3 = WORK / 'primary_v3'                 # kelas v3: 0 pisau, 1 gunting
PRIM = WORK / 'primary_v4'
SEC = WORK / 'secondary_gunting'
YOLO = HERE / 'yolov5'
DATA = WORK / 'data_v4.yaml'
RUN = 'gunting_v4'
CLASSES = ['gunting']
V3_GUNTING = 1
SECONDARY = [   # dir = nama folder di work/raw (sama dengan train_local.py, jadi tidak diunduh ulang di laptop)
    dict(workspace='research-joczo', project='scissors-laii6', version=1, dir='d0_scissors-laii6'),
    dict(workspace='project-wxakk', project='scissor-chair-detection', version=1, dir='d4_scissor-chair-detection'),
    dict(workspace='dinuo-bob', project='scissors-oiawb', version=6, dir='d5_scissors-oiawb'),
    dict(workspace='scissors1', project='objects_new3_project-3', version=1, dir='d6_objects_new3_project-3'),
    dict(workspace='scissors1', project='objects_all_project-3', version=1, dir='d7_objects_all_project-3'),
    dict(workspace='mbb-hrfxf', project='knife-detection-3wp7q', version=2, dir='d2_knife-detection-3wp7q'),
]
DEDUP = {'d6_objects_new3_project-3', 'd7_objects_all_project-3'}   # dua dataset ini banyak berisi foto yang sama


def is_scissors(name):
    n = name.lower().strip()
    return n.startswith('scissor') or n == 'gunting'


def names_of(yml):
    n = yaml.safe_load(open(yml, encoding='utf-8'))['names']
    return [str(n[k]) for k in sorted(n)] if isinstance(n, dict) else [str(x) for x in n]


def box(parts):
    v = list(map(float, parts[1:]))
    if len(v) > 4:                                                   # poligon -> kotak
        xs, ys = v[0::2], v[1::2]
        v = [(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)]
    return '0 ' + ' '.join(f'{x:.6f}' for x in v[:4])


# ---------------------------------------------------------------- pack (laptop)
def pack(a):
    assert (PRIM3 / 'train' / 'images').is_dir(), 'work/primary_v3 belum ada: jalankan train_v3.py --stage prepare'
    out = HERE / 'v4_upload.zip'
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(HERE / 'train_v4.py', 'train_v4.py')
        for p in PRIM3.rglob('*'):
            if p.is_file() and not p.name.endswith('.cache'):
                z.write(p, Path('primary_v3') / p.relative_to(PRIM3))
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


def build_primary(src):
    if PRIM.exists():
        shutil.rmtree(PRIM)
    stat = Counter()
    for sp in ('train', 'val', 'test'):
        for sub in ('images', 'labels'):
            (PRIM / sp / sub).mkdir(parents=True)
        for img in sorted((src / sp / 'images').iterdir()):
            lbl = src / sp / 'labels' / (img.stem + '.txt')
            rows = ['0 ' + ' '.join(p[1:5]) for p in (l.split() for l in
                    (lbl.read_text().splitlines() if lbl.exists() else [])) if len(p) >= 5 and int(p[0]) == V3_GUNTING]
            shutil.copy(img, PRIM / sp / 'images' / img.name)
            (PRIM / sp / 'labels' / (img.stem + '.txt')).write_text('\n'.join(rows))
            stat[(sp, 'gunting' if rows else 'negatif')] += 1
            stat[(sp, 'kotak')] += len(rows)
    for sp in ('train', 'val', 'test'):
        print(f'primer {sp:5}', {k[1]: v for k, v in stat.items() if k[0] == sp})


def build_secondary(a):
    seen = set()
    pos = defaultdict(list)                        # split -> [(img, rows, name)]
    neg = defaultdict(lambda: defaultdict(list))   # split -> jenis -> [(img, name)]
    for d in SECONDARY:
        ddir = RAW / d['dir']
        names = names_of(ddir / 'data.yaml')
        sc = {i for i, n in enumerate(names) if is_scissors(n)}
        for src, dst in (('train', 'train'), ('valid', 'val'), ('test', 'val')):
            for img in sorted(glob.glob(f'{ddir}/{src}/images/*')):
                stem = Path(img).stem
                if d['dir'] in DEDUP:
                    base = stem.split('.rf.')[0]
                    if base in seen:
                        continue
                    seen.add(base)
                lbl = ddir / src / 'labels' / f'{stem}.txt'
                parts = [l.split() for l in (lbl.read_text().splitlines() if lbl.exists() else [])]
                parts = [p for p in parts if len(p) >= 5]
                rows = [box(p) for p in parts if int(float(p[0])) in sc]
                name = f"{d['dir'][:2]}_{stem}"
                if rows:
                    pos[dst].append((img, rows, name))
                else:
                    kind = names[int(float(parts[0][0]))].lower() if parts else 'kosong'
                    neg[dst][kind].append((img, name))

    rnd = random.Random(0)
    if SEC.exists():
        shutil.rmtree(SEC)
    for sp in ('train', 'val'):
        for sub in ('images', 'labels'):
            (SEC / sp / sub).mkdir(parents=True)
        for img, rows, name in pos[sp]:
            shutil.copy(img, SEC / sp / 'images' / (name + Path(img).suffix))
            (SEC / sp / 'labels' / f'{name}.txt').write_text('\n'.join(rows))
        quota = int(len(pos[sp]) * a.neg_ratio)
        pools = {k: rnd.sample(v, len(v)) for k, v in sorted(neg[sp].items())}
        picked = Counter()
        while quota > 0 and any(pools.values()):                     # round-robin per jenis benda
            for k in list(pools):
                if pools[k] and quota > 0:
                    img, name = pools[k].pop()
                    shutil.copy(img, SEC / sp / 'images' / (name + Path(img).suffix))
                    (SEC / sp / 'labels' / f'{name}.txt').write_text('')
                    picked[k] += 1
                    quota -= 1
        print(f'sekunder {sp:5} gunting={len(pos[sp])} kotak={sum(len(r) for _, r, _ in pos[sp])} '
              f'negatif={sum(picked.values())} {dict(picked)}')


def build(a):
    src = Path(a.prepared) if a.prepared else PRIM3
    build_primary(src)
    download_missing()
    build_secondary(a)
    sec = sorted(str(p) for p in (SEC / 'train' / 'images').iterdir())
    prim = sorted(str(p) for p in (PRIM / 'train' / 'images').iterdir())
    (WORK / 'train_v4.txt').write_text('\n'.join(sec + prim * a.oversample) + '\n')
    yaml.safe_dump({'path': str(WORK), 'train': 'train_v4.txt',
                    'val': [str(SEC / 'val' / 'images'), str(PRIM / 'val' / 'images')],
                    'test': str(PRIM / 'test' / 'images'),
                    'nc': len(CLASSES), 'names': CLASSES}, open(DATA, 'w'), sort_keys=False)
    hyp = yaml.safe_load(open(YOLO / 'data/hyps/hyp.scratch-low.yaml'))
    hyp.update(hsv_h=0.02, hsv_s=0.8, hsv_v=0.5, scale=0.6, degrees=5.0, fliplr=0.5, mixup=0.05)
    yaml.safe_dump(hyp, open(WORK / 'hyp_v4.yaml', 'w'))
    print(f'train: {len(sec)} sekunder + {len(prim)} primer x{a.oversample} -> {DATA}')


# ---------------------------------------------------------------- train / test
def run(args):
    print('>', ' '.join(map(str, args)), flush=True)
    import subprocess
    subprocess.run([sys.executable, *map(str, args)], cwd=YOLO, check=True)


def train(a):
    last = WORK / 'runs' / RUN / 'weights' / 'last.pt'
    if a.resume and last.exists():
        return run(['train.py', '--resume', last])
    run(['train.py', '--img', 320, '--batch', a.batch, '--epochs', a.epochs, '--patience', 30,
         '--data', DATA, '--hyp', WORK / 'hyp_v4.yaml', '--weights', a.weights, '--workers', a.workers,
         *(['--cache', a.cache] if a.cache != 'none' else []),
         '--project', WORK / 'runs', '--name', RUN, '--exist-ok'])


def test(a):
    import onnxruntime as ort
    w = WORK / 'runs' / RUN / 'weights' / 'best.pt'
    run(['val.py', '--weights', w, '--data', DATA, '--img', 320, '--conf', 0.001, '--iou', 0.6,
         '--task', 'test', '--project', WORK / 'runs', '--name', RUN + '_test', '--exist-ok'])
    run(['export.py', '--weights', w, '--include', 'onnx', '--img', 320, '--opset', 12, '--simplify'])
    onnx = w.with_suffix('.onnx')
    o = ort.InferenceSession(str(onnx)).get_outputs()[0]
    assert o.shape[-1] == 5 + len(CLASSES), o.shape
    final = WORK / 'yolov5n_gunting.onnx'
    shutil.copy(onnx, final)
    print('OK ->', final, '| vision.names / vision.classes =', CLASSES)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', required=True, choices=['pack', 'build', 'train', 'test'])
    ap.add_argument('--prepared', default='', help='folder primary_v3 (default work/primary_v3)')
    ap.add_argument('--neg-ratio', type=float, default=0.7, help='negatif sekunder = rasio x gambar gunting sekunder')
    ap.add_argument('--oversample', type=int, default=2, help='ulangi data primer di train N kali')
    ap.add_argument('--weights', default='yolov5n.pt')
    ap.add_argument('--epochs', type=int, default=150)
    ap.add_argument('--batch', type=int, default=64)
    ap.add_argument('--workers', type=int, default=min(8, os.cpu_count() or 2))
    ap.add_argument('--cache', default='none', choices=['none', 'ram', 'disk'])
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()
    {'pack': pack, 'build': build, 'train': train, 'test': test}[a.stage](a)
