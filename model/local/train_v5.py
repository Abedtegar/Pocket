"""Training v5: kelas [gunting, pisau] = rekaman kacamata sendiri (Roboflow "senjata tajam" v1) + data sekunder.

- Primer: ekspor Roboflow (nama file tanpa awalan sesi) dicocokkan ke sesi rekaman lewat thumbnail frame bernomor
  sama. Split PER SESI: --test-sess tidak pernah dilatih; val = 15% frame terakhir tiap sesi latih.
- Sekunder positif: gunting (scissors-laii6, scissor-chair, scissors-oiawb, objects_new3/all) dan pisau
  (knife-detection, objects_new3/all).
- Sekunder negatif (hard negative): gambar tanpa gunting/pisau (palu, pulpen, sendok, garpu, kunci pas, kursi),
  dibatasi --neg-ratio x gambar positif sekunder, merata per jenis. Gambar berisi `cutter` dibuang (mirip pisau).

Di laptop:
    .venv/Scripts/python train_v5.py --stage prepare        # -> work/primary_v5 + v5_upload.zip
Di server GPU (lihat model/remote_train_v5.sh):
    python train_v5.py --stage build --prepared upload_v5/primary_v5
    python train_v5.py --stage train
    python train_v5.py --stage test
"""
import argparse, glob, json, os, random, re, shutil, subprocess, sys, time, zipfile
from collections import Counter, defaultdict
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
WORK = HERE / 'work'
RAW = WORK / 'raw'
PRIM = WORK / 'primary_v5'
SEC = WORK / 'secondary_v5'
YOLO = HERE / 'yolov5'
DATA = WORK / 'data_v5.yaml'
RUN = 'gunting_pisau_v5'
CLASSES = ['gunting', 'pisau']
SYN = {'gunting': 'gunting', 'scissors': 'gunting', 'scissor': 'gunting',
       'pisau': 'pisau', 'knife': 'pisau', 'knives': 'pisau'}
REJECT = {'cutter', 'machete', 'sickle', 'celurit', 'parang', 'golok'}     # mirip senjata: jangan jadi negatif
SECONDARY = [   # dir = nama folder di work/raw (sama dengan train_local.py)
    dict(workspace='research-joczo', project='scissors-laii6', version=1, dir='d0_scissors-laii6'),
    dict(workspace='project-wxakk', project='scissor-chair-detection', version=1, dir='d4_scissor-chair-detection'),
    dict(workspace='dinuo-bob', project='scissors-oiawb', version=6, dir='d5_scissors-oiawb'),
    dict(workspace='scissors1', project='objects_new3_project-3', version=1, dir='d6_objects_new3_project-3'),
    dict(workspace='scissors1', project='objects_all_project-3', version=1, dir='d7_objects_all_project-3'),
    dict(workspace='mbb-hrfxf', project='knife-detection-3wp7q', version=2, dir='d2_knife-detection-3wp7q'),
]
DEDUP = {'d6_objects_new3_project-3', 'd7_objects_all_project-3'}   # banyak foto yang sama di kedua dataset


def proj_root():
    p = HERE.parents
    return p[1] if len(p) > 1 else p[-1]


def names_of(yml):
    n = yaml.safe_load(open(yml, encoding='utf-8'))['names']
    return [str(n[k]) for k in sorted(n)] if isinstance(n, dict) else [str(x) for x in n]


def cls_of(name):
    n = name.lower().strip()
    if n.startswith('scissors'):                     # mis. 'scissors - v1 2022-08-22 11-13am'
        n = 'scissors'
    return CLASSES.index(SYN[n]) if n in SYN else None


def box(parts, c):
    v = list(map(float, parts[1:]))
    if len(v) > 4:                                   # poligon -> kotak
        xs, ys = v[0::2], v[1::2]
        v = [(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)]
    return f'{c} ' + ' '.join(f'{x:.6f}' for x in v[:4])


# ---------------------------------------------------------------- prepare (laptop)
def find_sessions(raw_root):
    """session_id -> folder (meta.json, rekursif). Salinan ganda: pilih yang total ukuran frame terbesar."""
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
        dst = WORK / src.stem.replace(' ', '_')
        if not dst.exists():
            zipfile.ZipFile(src).extractall(dst)
        src = dst
    names = names_of(src / 'data.yaml')
    cmap = {i: cls_of(n) for i, n in enumerate(names) if cls_of(n) is not None}
    print('kelas primer:', {names[i]: CLASSES[c] for i, c in cmap.items()},
          'diabaikan:', [n for i, n in enumerate(names) if i not in cmap])
    sessions = find_sessions(a.raw)
    print('sesi rekaman:', {k: str(v) for k, v in sorted(sessions.items())})
    cache = {}

    def sess_thumb(s, num):
        if (s, num) not in cache:
            f = sessions[s] / 'frames' / f'{num}.jpg'
            cache[(s, num)] = thumb(f) if f.exists() else None
        return cache[(s, num)]

    items, miss = {}, 0
    for img in sorted(glob.glob(f'{src}/*/images/*')):
        base = Path(img).name
        m = re.match(r'(S\d+)_(\d+)_', base)
        if m:
            sid, num = m.groups()
        else:
            num = base.split('_')[0]
            im = thumb(img)
            cand = sorted((float(np.abs(t - im).mean()), s) for s in sessions
                          if im is not None and (t := sess_thumb(s, num)) is not None)
            if not cand or cand[0][0] > 5:
                miss += 1
                print('!! sesi tidak ditemukan, dilewati:', base, cand[:1])
                continue
            sid = cand[0][1]
        lbl = Path(img).parent.parent / 'labels' / (Path(img).stem + '.txt')
        rows = [box(p, cmap[int(float(p[0]))])
                for p in (l.split() for l in (lbl.read_text().splitlines() if lbl.exists() else []))
                if len(p) >= 5 and int(float(p[0])) in cmap]
        key = (sid, num)
        if key not in items or len(rows) > len(items[key][1]):
            items[key] = (img, rows)
    print(f'{len(items)} frame unik, {miss} tidak cocok ke sesi mana pun')

    by_sess = defaultdict(list)
    for (sid, num), v in items.items():
        by_sess[sid].append((num, v))
    print('\nisi per sesi (gambar | kotak gunting | kotak pisau | tanpa label):')
    for sid, lst in sorted(by_sess.items()):
        c = Counter(CLASSES[int(r.split()[0])] for _, (_, rows) in lst for r in rows)
        print(f'  {sid}: {len(lst):5} | {c["gunting"]:5} | {c["pisau"]:5} | {sum(not r for _, (_, r) in lst)}')

    test = set(filter(None, a.test_sess.split(',')))
    if PRIM.exists():
        shutil.rmtree(PRIM)
    stat = Counter()
    for sid, lst in sorted(by_sess.items()):
        lst.sort()
        n_val = 0 if sid in test else max(1, round(len(lst) * a.val_frac))
        for k, (num, (img, rows)) in enumerate(lst):
            sp = 'test' if sid in test else ('val' if k >= len(lst) - n_val else 'train')
            for sub in ('images', 'labels'):
                (PRIM / sp / sub).mkdir(parents=True, exist_ok=True)
            shutil.copy(img, PRIM / sp / 'images' / f'{sid}_{num}.jpg')
            (PRIM / sp / 'labels' / f'{sid}_{num}.txt').write_text('\n'.join(rows))
            stat[(sp, 'gambar')] += 1
            stat[(sp, sid)] += 1
            for r in rows:
                stat[(sp, CLASSES[int(r.split()[0])])] += 1
    print()
    for sp in ('train', 'val', 'test'):
        print(f'{sp:5}', {k[1]: v for k, v in sorted(stat.items()) if k[0] == sp})

    out = HERE / 'v5_upload.zip'
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(HERE / 'train_v5.py', 'train_v5.py')
        for p in PRIM.rglob('*'):
            if p.is_file() and not p.name.endswith('.cache'):
                z.write(p, Path('primary_v5') / p.relative_to(PRIM))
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


def build_secondary(a):
    seen = set()
    pos = defaultdict(list)                        # split -> [(img, rows, name)]
    neg = defaultdict(lambda: defaultdict(list))   # split -> jenis -> [(img, name)]
    dropped = Counter()
    for d in SECONDARY:
        ddir = RAW / d['dir']
        names = names_of(ddir / 'data.yaml')
        cm = {i: cls_of(n) for i, n in enumerate(names) if cls_of(n) is not None}
        rej = {i for i, n in enumerate(names) if n.lower().strip() in REJECT}
        for src, dst in (('train', 'train'), ('valid', 'val'), ('test', 'val')):
            for img in sorted(glob.glob(f'{ddir}/{src}/images/*')):
                stem = Path(img).stem
                if d['dir'] in DEDUP:
                    base = stem.split('.rf.')[0]
                    if base in seen:
                        continue
                    seen.add(base)
                lbl = ddir / src / 'labels' / f'{stem}.txt'
                parts = [p for p in (l.split() for l in (lbl.read_text().splitlines() if lbl.exists() else []))
                         if len(p) >= 5]
                if any(int(float(p[0])) in rej for p in parts):
                    dropped[dst] += 1
                    continue
                rows = [box(p, cm[int(float(p[0]))]) for p in parts if int(float(p[0])) in cm]
                name = f"{d['dir'][:2]}_{stem}"
                if rows:
                    pos[dst].append((img, rows, name))
                else:
                    kind = names[int(float(parts[0][0]))].lower() if parts else 'kosong'
                    neg[dst][kind].append((img, name))

    rnd = random.Random(0)
    if SEC.exists():
        shutil.rmtree(SEC, ignore_errors=True)   # Windows kadang mengunci folder kosong
    for sp in ('train', 'val'):
        for sub in ('images', 'labels'):
            (SEC / sp / sub).mkdir(parents=True, exist_ok=True)
        box_n = Counter()
        for img, rows, name in pos[sp]:
            shutil.copy(img, SEC / sp / 'images' / (name + Path(img).suffix))
            (SEC / sp / 'labels' / f'{name}.txt').write_text('\n'.join(rows))
            box_n.update(CLASSES[int(r.split()[0])] for r in rows)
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
        print(f'sekunder {sp:5} positif={len(pos[sp])} kotak={dict(box_n)} '
              f'negatif={sum(picked.values())} {dict(picked)} dibuang(cutter dll)={dropped[sp]}')


def build(a):
    if a.prepared and Path(a.prepared).resolve() != PRIM.resolve():
        if PRIM.exists():
            shutil.rmtree(PRIM)
        shutil.copytree(a.prepared, PRIM)
    download_missing()
    build_secondary(a)
    sec = sorted(str(p) for p in (SEC / 'train' / 'images').iterdir())
    prim = sorted(str(p) for p in (PRIM / 'train' / 'images').iterdir())
    (WORK / 'train_v5.txt').write_text('\n'.join(sec + prim * a.oversample) + '\n')
    cfg = {'path': str(WORK), 'train': 'train_v5.txt',
           'val': [str(SEC / 'val' / 'images'), str(PRIM / 'val' / 'images')],
           'nc': len(CLASSES), 'names': CLASSES}
    if (PRIM / 'test' / 'images').is_dir():
        cfg['test'] = str(PRIM / 'test' / 'images')
    yaml.safe_dump(cfg, open(DATA, 'w'), sort_keys=False)
    hyp = yaml.safe_load(open(YOLO / 'data/hyps/hyp.scratch-low.yaml'))
    hyp.update(hsv_h=0.02, hsv_s=0.8, hsv_v=0.5, scale=0.6, degrees=5.0, fliplr=0.5, mixup=0.05)
    yaml.safe_dump(hyp, open(WORK / 'hyp_v5.yaml', 'w'))
    print(f'train: {len(sec)} sekunder + {len(prim)} primer x{a.oversample} -> {DATA}')


# ---------------------------------------------------------------- train / test
def run(args):
    print('>', ' '.join(map(str, args)), flush=True)
    subprocess.run([sys.executable, *map(str, args)], cwd=YOLO, check=True)


def train(a):
    last = WORK / 'runs' / RUN / 'weights' / 'last.pt'
    if a.resume and last.exists():
        return run(['train.py', '--resume', last])
    run(['train.py', '--img', 320, '--batch', a.batch, '--epochs', a.epochs, '--patience', 30,
         '--data', DATA, '--hyp', WORK / 'hyp_v5.yaml', '--weights', a.weights, '--workers', a.workers,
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
    final = WORK / 'yolov5n_gunting_pisau.onnx'
    shutil.copy(onnx, final)
    print('OK ->', final, '| vision.names / vision.classes =', CLASSES)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', required=True, choices=['prepare', 'build', 'train', 'test'])
    ap.add_argument('--primary', default=str(HERE.parent / 'senjata tajam.v1-gunting-pisau.yolov5pytorch.zip'),
                    help='ekspor Roboflow (zip atau folder)')
    ap.add_argument('--raw', default=str(proj_root() / 'dataset_raw'), help='folder berisi sesi rekaman (meta.json)')
    ap.add_argument('--test-sess', default='S004,S008', help='sesi primer untuk test (tidak dilatih); "" = semua dilatih')
    ap.add_argument('--val-frac', type=float, default=0.15)
    ap.add_argument('--prepared', default='', help='folder primary_v5 hasil prepare (di server)')
    ap.add_argument('--neg-ratio', type=float, default=0.5, help='negatif sekunder = rasio x gambar positif sekunder')
    ap.add_argument('--oversample', type=int, default=1, help='ulangi data primer di train N kali')
    ap.add_argument('--weights', default='yolov5n.pt')
    ap.add_argument('--epochs', type=int, default=150)
    ap.add_argument('--batch', type=int, default=64)
    ap.add_argument('--workers', type=int, default=min(8, os.cpu_count() or 2))
    ap.add_argument('--cache', default='none', choices=['none', 'ram', 'disk'])
    ap.add_argument('--resume', action='store_true')
    a = ap.parse_args()
    {'prepare': prepare, 'build': build, 'train': train, 'test': test}[a.stage](a)
