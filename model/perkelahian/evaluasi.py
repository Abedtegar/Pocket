"""Menilai skor model perkelahian dengan aturan rancangan bagian 7.

    python model/perkelahian/evaluasi.py skor.csv --data sbc/dataset_raw

skor.csv: `session,t,prob`, satu baris per gambar yang dinilai (t = detik di times.csv; hasil pemanasan model tidak ditulis).
Ambang dipilih hanya dari bagian `ambang`, lalu dipakai sekali pada bagian `uji`.
"""
from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sbc"))
from data import FIGHT, load_sessions  # noqa: E402
from guardian.fight.logic import FightFilter, SecondScore  # noqa: E402

NEED, WINDOW, COOLDOWN_S = 3, 5, 60     # sama dengan `fight` dan `alerts.cooldown_s` di config.yaml (dicek test)
LATE_S = 5                              # catatan masih dihitung sampai 5 detik setelah aksi selesai
TARGET, MAX_PER_HOUR, MIN_SCENES = 0.70, 1.0, 50
Z = 1.959964


def load_scores(path: str | Path) -> dict[str, list[tuple[float, float]]]:
    out = defaultdict(list)
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out[r["session"]].append((float(r["t"]), float(r["prob"])))
    return {k: sorted(v) for k, v in out.items()}


def alarms(scores: list[tuple[float, float]], threshold: float) -> list[float]:
    """Waktu setiap catatan `fight`, dengan saringan yang sama dengan di vest."""
    second, keep, out = SecondScore(), FightFilter(), []
    for t, p in scores:
        done = second.add(t, p)
        if done and keep.add(*done, threshold, NEED, WINDOW) is not None and (not out or t - out[-1] >= COOLDOWN_S):
            out.append(t)
    return out


def evaluate(sessions: list, scores: dict, threshold: float) -> dict:
    """Tiap adegan dinilai sendiri, supaya jeda 60 s dari adegan sebelumnya tidak menutupinya.
    Catatan salah dihitung dari waktu di luar perkelahian saja, termasuk jamnya."""
    scenes, false, seconds, other = [], [], defaultdict(int), []
    for s in sessions:
        sc = scores.get(s.id)
        if not sc:
            raise ValueError(f"tidak ada skor untuk sesi {s.id}")
        fights = [(k, a, b + LATE_S) for k, a, b in s.actions if k in FIGHT]
        for kind, a, b in fights:
            scenes.append((kind, s.place, bool(alarms([x for x in sc if a <= x[0] <= b], threshold))))
        calm = [x for x in sc if not any(a <= x[0] <= b for _, a, b in fights)]
        seconds[s.place] += len({int(t) for t, _ in calm})
        hits = alarms(calm, threshold)
        false += [s.place] * len(hits)
        other += [(k, any(a <= t <= b + LATE_S for t in hits)) for k, a, b in s.actions if k not in FIGHT]
    return {"scenes": scenes, "false": false, "seconds": dict(seconds), "other": other}


def wilson(k: int, n: int) -> tuple[float, float]:
    if not n:
        return 0.0, 1.0
    p, d = k / n, 1 + Z * Z / n
    mid, half = (p + Z * Z / (2 * n)) / d, Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def _solve(k: int, p: float) -> float:
    """Rata-rata Poisson yang membuat peluang `<= k` sama dengan p."""
    lo, hi = 0.0, 10.0 * k + 20
    for _ in range(100):
        m = (lo + hi) / 2
        term = total = math.exp(-m)
        for i in range(1, k + 1):
            term *= m / i
            total += term
        lo, hi = (m, hi) if total > p else (lo, m)
    return lo


def poisson_upper(k: int) -> float:
    """Batas atas 95% satu sisi: 0 -> 3,0; 1 -> 4,7; 5 -> 10,5 (angka di rancangan bagian 7)."""
    return _solve(k, 0.05)


def poisson_lower(k: int) -> float:
    return _solve(k - 1, 0.95) if k else 0.0


def pick_threshold(sessions: list, scores: dict) -> float:
    """Yang paling banyak mengenali adegan di bagian `ambang` tanpa melebihi 1 catatan salah per jam; seri = yang di tengah."""
    part = [s for s in sessions if s.part == "ambang"]
    if not any(k in FIGHT for s in part for k, _, _ in s.actions):
        raise ValueError("bagian `ambang` belum punya adegan perkelahian")

    def rank(th: float):
        r = evaluate(part, scores, th)
        n, hours = len(r["false"]), sum(r["seconds"].values()) / 3600
        ok = n <= MAX_PER_HOUR * hours
        return ok, 0 if ok else -n, sum(hit for *_, hit in r["scenes"])
    ranks = {i / 100: rank(i / 100) for i in range(5, 100, 5)}
    best = [th for th, v in ranks.items() if v == max(ranks.values())]
    return best[len(best) // 2]


def verdict(k: int, n: int, false: int, hours: float) -> tuple[str, list[str]]:
    """"lolos", "tidak lolos", atau "belum cukup data", beserta sebabnya."""
    bad, short = [], []
    if n >= MIN_SCENES and k / n < TARGET or wilson(k, n)[1] < TARGET:
        bad.append(f"adegan terdeteksi di bawah {TARGET:.0%}")
    elif n < MIN_SCENES:
        short.append(f"adegan perkelahian baru {n}, perlu {MIN_SCENES}")
    if poisson_lower(false) > MAX_PER_HOUR * hours:
        bad.append("catatan salah lebih dari 1 per jam")
    elif poisson_upper(false) > MAX_PER_HOUR * hours:
        short.append(f"belum terbukti <= 1 catatan salah per jam: dengan {false} salah perlu {poisson_upper(false):.1f} jam, baru {hours:.1f}")
    return ("tidak lolos" if bad else "belum cukup data" if short else "lolos"), bad + short


def _rate(rows: list[bool]) -> str:
    lo, hi = wilson(sum(rows), len(rows))
    return f"{sum(rows)}/{len(rows)}" + (f" = {sum(rows) / len(rows):.0%} (95%: {lo:.0%}-{hi:.0%})" if rows else "")


def report(r: dict) -> str:
    k, n = sum(hit for *_, hit in r["scenes"]), len(r["scenes"])
    false, hours = len(r["false"]), sum(r["seconds"].values()) / 3600
    out = [f"Adegan terdeteksi: {_rate([h for *_, h in r['scenes']])}",
           f"Catatan salah: {false} dalam {hours:.2f} jam" + (f" = {false / hours:.2f} per jam (batas atas 95%: {poisson_upper(false) / hours:.2f})"
                                                             if hours else "")]
    out += [f"  {kind}: {_rate([h for k2, _, h in r['scenes'] if k2 == kind])}" for kind in FIGHT]
    for kind in sorted({k2 for k2, _ in r["other"]}):
        rows = [h for k2, h in r["other"] if k2 == kind]
        out.append(f"  {kind}: salah dikira perkelahian {sum(rows)}/{len(rows)}")
    for place, sec in sorted(r["seconds"].items()):
        out.append(f"  tempat {place}: {_rate([h for _, p, h in r['scenes'] if p == place])}, salah {r['false'].count(place)} dalam {sec / 3600:.2f} jam")
    what, why = verdict(k, n, false, hours)
    out.append(f"Putusan: {what.upper()}" + (f" ({'; '.join(why)})" if why else ""))
    out.append("Adegan dari orang dan tempat yang sama tidak saling bebas, jadi ketidakpastian sebenarnya lebih besar.")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("skor", type=Path)
    ap.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[2] / "sbc/dataset_raw")
    a = ap.parse_args()
    sessions, scores = load_sessions(a.data), load_scores(a.skor)
    test = [s for s in sessions if s.part == "uji"]
    if not test:
        raise SystemExit("Belum ada sesi dengan bagian `uji`")
    th = pick_threshold(sessions, scores)
    print(f"Ambang {th:.2f}, dipilih dari bagian `ambang`\n{report(evaluate(test, scores, th))}")


if __name__ == "__main__":
    main()
