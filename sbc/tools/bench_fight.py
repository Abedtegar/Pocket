"""Ukur P1: kuatkah Orange Pi menjalankan YOLO pisau/gunting dan model perkelahian bersamaan?

    .venv/bin/python tools/bench_fight.py --model ../model/perkelahian/work/kecepatan_BELUM_TERLATIH.onnx
    .venv/bin/python tools/bench_fight.py --model ... --video uji.mp4          # atau --folder dataset_raw/S###_.../frames

Dua tahap (masing-masing --menit 20): YOLO saja 3 fps, lalu YOLO 3 fps + perkelahian 5 fps. Keduanya lewat proses pekerja yang sama dengan
guardian (prioritas, core, dan thread dari config.yaml). Cara menyiapkan vest: model/perkelahian/README.md.
"""
from __future__ import annotations

import argparse
import statistics
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from guardian.config import BASE_DIR, load_config  # noqa: E402
from guardian.fight.worker import FightWorker  # noqa: E402
from guardian.sysinfo import cpu_mhz, cpu_temp_c  # noqa: E402
from guardian.vision.preprocess import PreprocessConfig  # noqa: E402
from guardian.vision.worker import WorkerClient  # noqa: E402

HOT_C, MAX_SLOWER, MIN_FREE_MB = 68, 1.10, 100     # tabel P1 di rancangan; batas RAM sisa (awal)
MIN_FPS = 4.9                                       # target 5, dikurangi 2% karena tempo dihitung dari jam


def load_frames(args) -> list[bytes]:
    if args.folder:
        frames = [p.read_bytes() for p in sorted(Path(args.folder).glob("*.jpg"))[:300]]
    else:
        images = []
        if args.video:
            cap = cv2.VideoCapture(args.video)
            while len(images) < 300 and (got := cap.read())[0]:
                images.append(cv2.resize(got[1], (320, 240)))
        else:
            base = cv2.resize(np.random.default_rng(0).integers(0, 255, (12, 16, 3), np.uint8), (320, 240))
            images = [np.roll(base, 8 * i, axis=1) for i in range(40)]      # pola warna yang bergeser
        frames = [cv2.imencode(".jpg", i, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes() for i in images]
    if not frames:
        raise SystemExit("tidak ada gambar uji")
    return frames


def loop(fps: float, until: float, work, out: list, errors: list) -> None:
    """Panggil work() sesuai tempo; yang terlambat dilewati, seperti vest yang selalu mengambil frame terbaru."""
    due, n = time.monotonic(), 0
    try:
        while (now := time.monotonic()) < until:
            if now < due:
                time.sleep(due - now)
                continue
            out.append(work(n))
            n += 1
            due = max(due + 1 / fps, time.monotonic())
    except Exception as e:
        errors.append(f"{type(e).__name__}: {e}")


def rss_mb(pid: int) -> float:
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS"):
            return int(line.split()[1]) / 1024
    return 0.0


def free_mb() -> float:
    return next(int(x.split()[1]) / 1024 for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable"))


def stage(name: str, seconds: float, loops: list, workers: list) -> dict:
    """loops: [(nama, fps, fungsi)]. Mencetak lalu mengembalikan angka tahap ini."""
    print(f"\n== {name}: {seconds / 60:g} menit ==", flush=True)
    start, errors, results, samples = time.monotonic(), [], {n: [] for n, _, _ in loops}, []
    threads = [threading.Thread(target=loop, args=(fps, start + seconds, f, results[n], errors), daemon=True) for n, fps, f in loops]
    for t in threads:
        t.start()
    shown = start
    while any(t.is_alive() for t in threads):
        time.sleep(1)
        samples.append((cpu_temp_c(), cpu_mhz(), free_mb()))
        if time.monotonic() - shown >= 60:
            shown = time.monotonic()
            print(f"  {(shown - start) / 60:4.0f} menit: {samples[-1][0]} °C, {samples[-1][1]} MHz, RAM sisa {samples[-1][2]:.0f} MB", flush=True)
    if errors:
        raise SystemExit(f"GAGAL DIUKUR: {'; '.join(errors)}")
    res = {"free": min(s[2] for s in samples)}
    for n, _, _ in loops:
        ms = sorted(results[n])
        res[n] = {"mean": statistics.mean(ms), "fps": len(ms) / seconds}
        print(f"{n:<12} rata-rata {res[n]['mean']:6.1f} ms, p95 {ms[int(len(ms) * 0.95)]:6.1f} ms, {res[n]['fps']:.2f} fps, "
              f"menghitung {sum(ms) / seconds / 10:.0f}% waktu")
    temps, mhz = [s[0] for s in samples if s[0] is not None], [s[1] for s in samples if s[1]]
    res["temp"] = max(temps) if temps else None
    if temps:
        print(f"Suhu         {temps[0]} -> {temps[-1]} °C, tertinggi {max(temps)}; di bawah {HOT_C} °C "
              f"{100 * sum(t < HOT_C for t in temps) / len(temps):.0f}% waktu")
    else:
        print("Suhu         tidak terbaca")
    print(f"CPU          {f'rata-rata {statistics.mean(mhz):.0f} MHz, terendah {min(mhz)}' if mhz else 'MHz tidak terbaca'}")
    print(f"RAM          sisa paling sedikit {res['free']:.0f} MB; proses " + ", ".join(f"{w.NAME} {rss_mb(w.proc.pid):.0f} MB" for w in workers))
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", help="model perkelahian (bawaan: fight.model di config.yaml)")
    ap.add_argument("--menit", type=float, default=20, help="lama tiap tahap")
    ap.add_argument("--video")
    ap.add_argument("--folder", help="folder berisi *.jpg")
    args = ap.parse_args()
    frames, cfg = load_frames(args), load_config()
    vision, fight = cfg.section("vision"), cfg.section("fight")
    if args.model:
        fight["model"] = str(Path(args.model).resolve())
    broken: list[str] = []
    yolo = WorkerClient(vision, BASE_DIR, lambda e: e and broken.append(e))
    model = FightWorker(fight, BASE_DIR, lambda e: e and broken.append(e))
    pre = PreprocessConfig.from_dict(cfg.section("camera").get("preprocess"))
    opts = {"detect": True, "conf": vision["conf"], "wake_conf": vision["adaptive"]["wake_conf"], "iou": vision["iou"],
            "targets": vision["classes"], "view": False}
    yolo_loop = ("YOLO", float(vision["max_fps"]), lambda n: yolo.process(frames[n % len(frames)], pre, opts)["lat"]["total"])
    fight_loop = ("perkelahian", float(fight["fps"]), lambda n: model.process(frames[n % len(frames)], time.monotonic())["ms"])
    try:
        model.warm()                        # model salah ketahuan sekarang, bukan setelah 20 menit
        yolo.warm()
        if broken:
            raise SystemExit(f"GAGAL DIUKUR: {'; '.join(broken)}")
        model.close()
        yolo.process(frames[0], pre, opts)
        base = stage("Tahap 1, YOLO saja", args.menit * 60, [yolo_loop], [yolo])
        model.warm()
        model.process(frames[0], 0.0)
        both = stage("Tahap 2, YOLO + perkelahian", args.menit * 60, [yolo_loop, fight_loop], [yolo, model])
    finally:
        yolo.close()
        model.close()

    slower = both["YOLO"]["mean"] / base["YOLO"]["mean"]
    checks = [(f"perkelahian {both['perkelahian']['fps']:.2f} fps (batas >= {MIN_FPS:g})", both["perkelahian"]["fps"] >= MIN_FPS),
              (f"waktu hitung YOLO {100 * (slower - 1):+.0f}% (batas +10%)", slower <= MAX_SLOWER),
              (f"RAM sisa {both['free']:.0f} MB (batas {MIN_FREE_MB})", both["free"] >= MIN_FREE_MB),
              (f"suhu tertinggi {both['temp']} °C (batas < {HOT_C})", None if both["temp"] is None else both["temp"] < HOT_C)]
    print("\n== Putusan P1 ==")
    for text, ok in checks:
        print(f"{'?    ' if ok is None else 'LULUS' if ok else 'GAGAL'}  {text}")
    if base["temp"] is not None and base["temp"] >= HOT_C:
        print(f"YOLO saja sudah {base['temp']} °C: selesaikan pendinginan dulu, lalu ukur lagi.")
    passed = all(ok for _, ok in checks)
    print("P1 LULUS" if passed else "P1 BELUM TERBUKTI: suhu tidak terbaca" if all(ok is not False for _, ok in checks) else "P1 GAGAL")
    if args.menit < 20:
        print("Catatan: kurang dari 20 menit per tahap, suhunya belum mewakili.")


if __name__ == "__main__":
    main()
