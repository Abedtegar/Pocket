"""Memandu rekaman adegan perkelahian pura-pura dan pembandingnya lewat kamera vest (docs/PANDUAN_REKAM_PERKELAHIAN.md).

    .venv/bin/python tools/record_fight.py --percobaan --pemeran dewasa1 dewasa2 --lokasi halaman      # P1b, ±10 menit
    .venv/bin/python tools/record_fight.py --bagian latih --pemeran remaja1 remaja2 --lokasi aula --cahaya redup
    .venv/bin/python tools/record_fight.py --bagian uji --pemeran remaja5 remaja6 --lokasi lapangan --biasa 60
    .venv/bin/python tools/record_fight.py --klip S001      # potongan video tanpa suara untuk penonton yang menebak

Jalankan di vest saat guardian berjalan. Pakai nama samaran, minta izin tertulis dulu, dan jangan memasukkan rekaman ke git.
Selama merekam, deteksi pisau dan gunting berhenti.
"""
from __future__ import annotations

import argparse
import csv
import getpass
import json
import random
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from record_voice import login

ROOT = Path(__file__).resolve().parents[1] / "dataset_raw"
CLIPS = Path(__file__).resolve().parents[2] / "model/perkelahian/work/klip"
SESSION_MIN = 25        # rekaman biasa dipotong per sesi, di bawah recorder.max_s (30 menit)
TEXT = {
    "pukul": "A pura-pura MEMUKUL B beberapa kali (tidak kena)",
    "dorong": "A pura-pura MENDORONG B sampai mundur atau jatuh ke matras",
    "tarik": "A MENARIK lengan atau baju B, B menolak",
    "peluk": "A dan B BERPELUKAN seperti bertemu teman",
    "tos": "A dan B TOS beberapa kali",
    "bercanda": "A dan B BERCANDA: saling colek dan tertawa",
    "menari": "A dan B MENARI atau berjoget",
    "olahraga": "A dan B BEROLAHRAGA: oper bola atau senam",
    "lari": "A dan B BERLARI atau kejar-kejaran",
    "kerumunan": "Semua pemeran BERKERUMUN dekat kamera sambil mengobrol",
    "tertutup": "TUTUP kamera dengan tangan atau kain",
}
FIGHT = ("pukul", "dorong", "tarik")


def scenes(trial: bool) -> list[tuple[str, str, str]]:
    """(jenis, gerak pemakai vest, jarak), diacak supaya penonton tidak bisa menebak dari urutannya."""
    if trial:
        out = [(k, g, ("2 m", "4 m")[(i + j) % 2]) for i, g in enumerate(("diam", "berjalan", "berlari"))
               for j, k in enumerate(FIGHT + ("bercanda", "peluk", "tos"))]
    else:
        out = [(k, g, d) for k in FIGHT for g in ("diam", "berjalan", "berlari") for d in ("1-2 m", "3-5 m")]
        out += [(k, g, d) for k in TEXT if k not in FIGHT for g, d in (("diam", "1-2 m"), ("berjalan", "3-5 m"))]
    return random.sample(out, len(out))


class Vest:
    def __init__(self, url: str, cookie: str):
        self.url, self.cookie = url, cookie

    def call(self, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(f"{self.url}/api/record/{path}", None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Cookie": self.cookie})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r)

    def t(self) -> float | None:
        """Detik sejak gambar pertama, jam yang sama dengan times.csv. None = rekaman berhenti atau kamera tidak mengirim gambar."""
        return self.call("status")["t"]


def say(text: str, auto: float | None) -> str:
    """Tunggu Enter, atau `auto` detik."""
    if auto is None:
        return input(f"{text} ").strip().lower()
    print(text, flush=True)
    time.sleep(auto)
    return ""


def act(vest: Vest, a, kind: str, rows: list, save) -> bool:
    """Satu adegan. False = rekaman sudah berhenti sendiri, atau kamera putus."""
    for n in (3, 2, 1):
        print(f"   {n}...", end="", flush=True)
        time.sleep(1)
    start, t0 = vest.t(), time.monotonic()
    if start is None:
        return False
    print("  MULAI", flush=True)
    end = None
    try:
        say("   Enter saat aksi SELESAI." if not a.otomatis else f"   {a.lama:g} detik", a.lama if a.otomatis else None)
        end = vest.t()
    finally:                                     # terputus di tengah: aksinya sudah terekam, jadi tetap dicatat
        rows.append((kind, start, round(end or start + time.monotonic() - t0, 3)))
        save()
    print("   SELESAI, diam sebentar", flush=True)
    time.sleep(3)
    return end is not None


def record(vest: Vest, a, todo: list | None, seconds: float = 0) -> bool:
    """Satu sesi. todo=None: pemakaian biasa selama `seconds`, tanpa adegan. True = selesai wajar."""
    try:
        name = vest.call("start", {"bagian": a.bagian, "pemeran": a.pemeran, "lokasi": a.lokasi, "cahaya": a.cahaya,
                                   "gerak": "campuran", "catatan": a.catatan})["session"]
    except urllib.error.HTTPError as e:
        sys.exit("Rekaman lain sedang berjalan. Hentikan dulu dari dashboard." if e.code == 409 else f"Gagal mulai: HTTP {e.code}")
    folder, rows, done, ok = a.root / name, [], [], False

    def save() -> None:
        with open(folder / "aksi.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([("jenis", "mulai_s", "selesai_s"), *rows])
    try:
        save()
        time.sleep(2)
        if vest.t() is None:
            sys.exit("Kamera tidak mengirim gambar. Periksa kabel USB kamera.")
        print(f"Merekam {name}. Ctrl+C = berhenti.")
        if todo is None:
            until = time.monotonic() + seconds
            while time.monotonic() < until and (t := vest.t()) is not None:
                print(f"\r   {t / 60:.1f} menit", end="", flush=True)
                time.sleep(2)
            ok = time.monotonic() >= until
            return ok
        i = 0
        while i < len(todo):
            kind, move, dist = todo[i]
            print(f"\n[{i + 1}/{len(todo)}]  {TEXT[kind]}\n   pemakai vest {move.upper()}, jarak {dist}")
            key = say("   Enter = siap, l = lewati, q = selesai:" if not a.otomatis else "   siap-siap", a.jeda if a.otomatis else None)
            if key == "q":
                break
            if key != "l":
                n = len(rows)
                try:
                    going = act(vest, a, kind, rows, save)
                finally:
                    done += [{"jenis": kind, "gerak": move, "jarak": dist, "mulai_s": r[1], "selesai_s": r[2]} for r in rows[n:]]
                if not going:
                    print("Rekaman berhenti: kamera putus, batas waktu, kartu SD penuh, atau dihentikan dari dashboard.\n"
                          "Adegan terakhir mungkin tidak lengkap. Jalankan lagi untuk sisanya.")
                    return False
                if not a.otomatis and say("   Enter = lanjut, u = ulangi:", None) == "u":
                    continue                     # yang gagal tetap dicatat, karena gerakannya sudah terekam
            i += 1
        ok = True
        return ok
    except OSError as e:
        sys.exit(f"Berhenti: {e}. Alat ini harus dijalankan di vest, dengan akun yang boleh menulis ke {a.root}.")
    finally:
        try:
            vest.call("stop", {})
        except urllib.error.HTTPError:           # 409: sudah berhenti sendiri
            pass
        meta = folder / "meta.json"
        if done and meta.exists():
            meta.write_text(json.dumps({**json.loads(meta.read_text(encoding="utf-8")), "adegan": done}, indent=2, ensure_ascii=False),
                            encoding="utf-8")
        print(f"\nTersimpan: {len(rows)} aksi di {folder}")


def clips(root: Path, sid: str, out: Path) -> None:
    """Potong tiap aksi menjadi video bisu bernomor. Jawabannya di kunci.csv, jangan diperlihatkan ke penonton."""
    found = sorted(root.glob(f"{sid}_*"))
    if len(found) != 1:
        sys.exit(f"Sesi {sid} tidak ditemukan di {root}")
    folder, out = found[0], out / sid
    out.mkdir(parents=True, exist_ok=True)
    with open(folder / "times.csv", encoding="utf-8") as f:
        times = [(folder / "frames" / f"{int(r['frame']):06d}.jpg", float(r["t"])) for r in csv.DictReader(f)]
    with open(folder / "aksi.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    made = []
    for i, r in enumerate(rows, 1):
        part = [(p, t) for p, t in times if float(r["mulai_s"]) - 1 <= t <= float(r["selesai_s"]) + 1]
        if len(part) < 2:
            print(f"Adegan {i} ({r['jenis']}) dilewati: tidak ada gambarnya, kamera putus saat itu.")
            continue
        made.append((i, r["jenis"]))
        with tempfile.NamedTemporaryFile("w", suffix=".txt") as lst:
            for (p, t), (_, after) in zip(part, part[1:]):
                lst.write(f"file '{p.resolve()}'\nduration {after - t:.3f}\n")
            lst.flush()
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst.name, "-vf", "fps=15",
                            "-pix_fmt", "yuv420p", str(out / f"{i:02d}.mp4")], check=True)
    with open(out / "kunci.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([("klip", "jenis", "jawaban"), *((f"{i:02d}", kind, "berkelahi" if kind in FIGHT else "bukan")
                                                                 for i, kind in made)])
    print(f"{len(made)} klip di {out}. Jangan perlihatkan kunci.csv ke penonton.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--percobaan", action="store_true", help="P1b: 2-3 orang dewasa, ±10 menit, masuk bagian latih")
    ap.add_argument("--bagian", choices=("latih", "ambang", "uji"))
    ap.add_argument("--pemeran", nargs="+", default=[], help="nama samaran, mis. remaja1 remaja2")
    ap.add_argument("--lokasi", default="", help="nama tempat, selalu ditulis sama")
    ap.add_argument("--cahaya", choices=("terang", "redup"), default="terang")
    ap.add_argument("--catatan", default="")
    ap.add_argument("--biasa", type=float, metavar="MENIT", help="rekam pemakaian biasa tanpa adegan (menghitung catatan salah)")
    ap.add_argument("--otomatis", action="store_true", help="tanpa Enter: jeda dan lama aksi tetap")
    ap.add_argument("--jeda", type=float, default=10, help="detik bersiap pada --otomatis")
    ap.add_argument("--lama", type=float, default=6, help="detik aksi pada --otomatis")
    ap.add_argument("--jumlah", type=int, help="batasi jumlah adegan")
    ap.add_argument("--klip", metavar="S001", help="buat klip untuk ditebak penonton, lalu keluar")
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--root", type=Path, default=ROOT)
    a = ap.parse_args()
    if a.klip:
        return clips(a.root, a.klip, CLIPS)
    a.bagian = "latih" if a.percobaan else a.bagian
    if not a.bagian or not a.pemeran or not a.lokasi.strip():
        sys.exit("Isi --pemeran, --lokasi, dan --bagian (atau --percobaan)")
    if not all(re.fullmatch(r"[\w-]{1,30}", p) for p in a.pemeran):
        sys.exit("--pemeran hanya huruf, angka, - dan _ (nama samaran)")
    vest = Vest(a.url, login(a.url, getpass.getpass("Password dashboard: ") if sys.stdin.isatty() else sys.stdin.readline().strip()))
    try:
        if a.biasa:
            left = a.biasa * 60
            while left > 0 and record(vest, a, None, min(left, SESSION_MIN * 60)):
                left -= SESSION_MIN * 60
        else:
            record(vest, a, scenes(a.percobaan)[:a.jumlah])
    except KeyboardInterrupt:
        print("\nDihentikan.")


if __name__ == "__main__":
    main()
