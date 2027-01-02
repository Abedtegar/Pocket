"""Membaca rekaman adegan perkelahian (KONTRAK.md bagian 5). Dipakai untuk melatih dan menguji.

    python model/perkelahian/data.py sbc/dataset_raw      # ringkasan isi dan pemeriksaan
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

FIGHT = ("pukul", "dorong", "tarik")
OTHER = ("peluk", "tos", "bercanda", "menari", "olahraga", "lari", "kerumunan", "tertutup")
PARTS = ("latih", "ambang", "uji")


@dataclass
class Session:
    id: str
    folder: Path
    frames: list[Path]
    t: list[float]
    actions: list[tuple[str, float, float]]
    people: list[str]
    place: str
    part: str

    def is_fight(self, t: float) -> bool:
        return any(kind in FIGHT and start <= t <= end for kind, start, end in self.actions)


def _load(folder: Path, meta: dict) -> Session:
    info = meta["info"]
    people = [str(p).strip().lower() for p in info.get("pemeran") or [] if str(p).strip()]
    place, part = str(info.get("lokasi") or "").strip().lower(), info["bagian"]
    if part not in PARTS:
        raise ValueError(f"{folder.name}: bagian '{part}' tidak dikenal, harus salah satu dari {', '.join(PARTS)}")
    if not people or not place:
        raise ValueError(f"{folder.name}: pemeran atau lokasi kosong di meta.json, kebocoran latih-uji tidak bisa diperiksa")
    for name in ("times.csv", "aksi.csv"):       # aksi.csv kosong = tidak ada aksi; berkasnya hilang = belum diketahui
        if not (folder / name).exists():
            raise ValueError(f"{folder.name}: {name} tidak ada")
    have = {p.name for p in (folder / "frames").glob("*.jpg")}
    frames, times = [], []
    with open(folder / "times.csv", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            name = f"{int(row['frame']):06d}.jpg"
            if name in have:                     # gambar boleh dihapus; waktunya tetap benar
                frames.append(folder / "frames" / name)
                times.append(float(row["t"]))
    if not frames:
        raise ValueError(f"{folder.name}: tidak ada gambar")
    actions = []
    with open(folder / "aksi.csv", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            kind, start, end = row["jenis"].strip(), float(row["mulai_s"]), float(row["selesai_s"])
            if kind not in FIGHT + OTHER:
                raise ValueError(f"{folder.name}: jenis aksi '{kind}' tidak dikenal")
            if not 0 <= start < end:
                raise ValueError(f"{folder.name}: waktu {kind} {start}-{end} tidak masuk akal")
            seen = [t for t in times if start <= t <= end]
            if not seen:
                raise ValueError(f"{folder.name}: {kind} {start}-{end} tidak punya gambar (kamera putus?). Hapus barisnya dari aksi.csv")
            actions.append((kind, start, end if end - seen[-1] <= 1 else seen[-1]))      # kamera putus di tengah aksi
    return Session(meta["session_id"], folder, frames, times, sorted(actions, key=lambda a: a[1]), people, place, part)


def load_sessions(root: str | Path) -> list[Session]:
    """Semua sesi yang punya `bagian`; rekaman lain di folder yang sama (pisau/gunting) dilewati."""
    sessions = []
    for path in sorted(Path(root).glob("*/meta.json")):
        meta = json.loads(path.read_text(encoding="utf-8"))
        if meta.get("info", {}).get("bagian"):
            sessions.append(_load(path.parent, meta))
    double = [i for i, n in Counter(s.id for s in sessions).items() if n > 1]
    if double:
        raise ValueError(f"nomor sesi ganda: {', '.join(double)}")
    test, rest = [s for s in sessions if s.part == "uji"], [s for s in sessions if s.part != "uji"]
    for what, of in (("orang", lambda s: set(s.people)), ("tempat", lambda s: {s.place})):
        for a in test:
            for b in rest:
                if leak := of(a) & of(b):
                    raise ValueError(f"{what} '{', '.join(sorted(leak))}' ada di data uji ({a.id}) dan di data {b.part} ({b.id}). "
                                     "Data uji harus orang dan tempat yang lain.")
    return sessions


if __name__ == "__main__":
    for s in load_sessions(sys.argv[1]):
        print(f"{s.id}  {s.part:6}  {s.place:15}  {s.t[-1] / 60:5.1f} menit  {', '.join(s.people)}  "
              f"{dict(Counter(k for k, _, _ in s.actions))}")
