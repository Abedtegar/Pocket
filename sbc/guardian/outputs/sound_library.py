"""Pustaka suara: WAV bawaan (sounds/*.wav) + suara kustom dari pengguna (data/sounds/*.wav).

ID suara: bawaan = nama file ("panic.wav"); kustom = "custom:<nama>".
Upload (WAV/MP3/M4A/WebM/...) dikonversi ffmpeg ke WAV PCM 16-bit mono 44.1 kHz agar aman untuk aplay.
"""
from __future__ import annotations

import re
import subprocess
import wave
from pathlib import Path

NAME_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
# hening di awal & akhir saja (areverse); stop_periods negatif akan ikut memotong jeda antar-kata
_TRIM = "silenceremove=start_periods=1:start_threshold=-40dB:start_silence=0.05"
TRIM_EDGES = f"{_TRIM},areverse,{_TRIM},areverse"
GAIN_STEPS = (0, 3, 6, 9, 12)
CUSTOM = "custom:"


class SoundError(ValueError):
    pass


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "_", (name or "").strip().lower()).strip("_-")
    return s[:40]


def _ffmpeg(args: list[str], timeout: float = 120) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *args], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        raise SoundError("ffmpeg tidak terpasang") from None
    except subprocess.TimeoutExpired:
        raise SoundError("pemrosesan audio terlalu lama") from None


def loudness(path: Path, af: str | None = None) -> tuple[float | None, float | None]:
    """(loudness terintegrasi LUFS, true-peak dBFS) setelah filter `af`, tanpa menulis file."""
    chain = f"{af},ebur128=peak=true" if af else "ebur128=peak=true"
    r = _ffmpeg(["-i", str(path), "-af", chain, "-f", "null", "-"])
    text = r.stderr.decode(errors="ignore")
    summary = text[text.rfind("Summary:"):] if "Summary:" in text else ""
    i = re.search(r"\bI:\s+(-?[\d.]+|-inf) LUFS", summary)
    p = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary)
    f = lambda m: None if not m or m.group(1) == "-inf" else float(m.group(1))  # noqa: E731
    return f(i), f(p)


def wav_duration(path: Path) -> float | None:
    try:
        with wave.open(str(path), "rb") as w:
            return round(w.getnframes() / float(w.getframerate()), 2)
    except Exception:
        return None


class SoundLibrary:
    def __init__(self, builtin_dir: Path, custom_dir: Path, max_bytes: int = 10 * 1024 * 1024,
                 max_seconds: float = 60.0, target_lufs: float = -10.0, max_gain_db: float = 12.0):
        self.builtin_dir = Path(builtin_dir)
        self.custom_dir = Path(custom_dir)
        self.max_bytes = max_bytes
        self.max_seconds = max_seconds
        self.target_lufs = target_lufs
        self.max_gain_db = max_gain_db

    # ---------------- baca ----------------
    def resolve(self, sound_id: str) -> Path | None:
        """Path file untuk ID suara, atau None bila tidak ada / ID tidak valid."""
        if not sound_id:
            return None
        if sound_id.startswith(CUSTOM):
            name = sound_id[len(CUSTOM):]
            if not NAME_RE.match(name):
                return None
            p = self.custom_dir / f"{name}.wav"
        else:
            if "/" in sound_id or "\\" in sound_id or not sound_id.endswith(".wav") or sound_id.startswith("."):
                return None
            p = self.builtin_dir / sound_id
        return p if p.is_file() else None

    def exists(self, sound_id: str) -> bool:
        return self.resolve(sound_id) is not None

    def list(self) -> list[dict]:
        out = []
        for p in sorted(self.builtin_dir.glob("*.wav")):
            out.append({"id": p.name, "label": p.stem, "builtin": True,
                        "duration_s": wav_duration(p), "size": p.stat().st_size})
        if self.custom_dir.is_dir():
            for p in sorted(self.custom_dir.glob("*.wav")):
                if NAME_RE.match(p.stem):
                    out.append({"id": CUSTOM + p.stem, "label": p.stem, "builtin": False,
                                "duration_s": wav_duration(p), "size": p.stat().st_size})
        return out

    # ---------------- ubah ----------------
    @staticmethod
    def _chain(gain_db: float) -> str:
        return (f"highpass=f=150,{TRIM_EDGES},volume={gain_db:g}dB,"
                "alimiter=limit=0.94:attack=2:release=60:level=false")

    def enhance(self, path: Path) -> dict:
        """Keraskan suara di tempat: potong hening tepi, buang bass, naikkan sampai target LUFS + limiter.

        Penguatan dicoba bertahap (0, 3, 6, ... dB) dan berhenti di langkah pertama yang mencapai target;
        di atas ~12 dB suara hampir tidak bertambah keras, hanya makin pecah.
        """
        before, _ = loudness(path)
        chosen, after = None, None
        for g in [s for s in GAIN_STEPS if s <= self.max_gain_db] or [0]:
            lufs, _ = loudness(path, self._chain(g))
            chosen, after = g, lufs
            if lufs is not None and lufs >= self.target_lufs - 0.5:  # toleransi: proses ulang tidak menambah gain
                break
        tmp = path.with_suffix(".enh.wav")
        r = _ffmpeg(["-loglevel", "error", "-y", "-i", str(path), "-af", self._chain(chosen),
                     "-ac", "1", "-ar", "44100", "-sample_fmt", "s16", str(tmp)])
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 100:
            tmp.unlink(missing_ok=True)
            raise SoundError("gagal mengeraskan suara (mungkin isinya hening semua)")
        tmp.replace(path)
        rnd = lambda v: None if v is None else round(v, 1)  # noqa: E731
        return {"lufs_before": rnd(before), "lufs_after": rnd(after), "gain_db": chosen,
                "duration_s": wav_duration(path)}

    def reenhance(self, sound_id: str) -> dict:
        if not sound_id.startswith(CUSTOM):
            raise SoundError("hanya suara kustom yang bisa dikeraskan")
        p = self.resolve(sound_id)
        if p is None:
            raise SoundError("suara tidak ditemukan")
        return {"id": sound_id, **self.enhance(p), "size": p.stat().st_size}

    def add(self, name: str, data: bytes, overwrite: bool = False, enhance: bool = True) -> dict:
        """Konversi `data` (format audio apa pun yang dikenal ffmpeg) lalu simpan sebagai suara kustom."""
        slug = slugify(name)
        if not NAME_RE.match(slug):
            raise SoundError("nama suara harus huruf/angka (maks 40 karakter)")
        if not data:
            raise SoundError("file kosong")
        if len(data) > self.max_bytes:
            raise SoundError(f"file terlalu besar (maks {self.max_bytes // (1024 * 1024)} MB)")
        dest = self.custom_dir / f"{slug}.wav"
        if dest.exists() and not overwrite:
            raise SoundError(f"suara '{slug}' sudah ada")
        self.custom_dir.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".tmp.wav")
        src = dest.with_suffix(".upload")  # file, bukan pipe: M4A iPhone (moov di akhir) butuh seek
        src.write_bytes(data)
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
               "-vn", "-ac", "1", "-ar", "44100", "-sample_fmt", "s16", "-t", str(self.max_seconds), str(tmp)]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=60)
        except FileNotFoundError:
            raise SoundError("ffmpeg tidak terpasang") from None
        except subprocess.TimeoutExpired:
            tmp.unlink(missing_ok=True)
            raise SoundError("konversi audio terlalu lama") from None
        finally:
            src.unlink(missing_ok=True)
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 100:
            tmp.unlink(missing_ok=True)
            err = r.stderr.decode(errors="ignore").strip().splitlines()
            raise SoundError("file bukan audio yang dikenali" + (f": {err[-1][:150]}" if err else ""))
        tmp.replace(dest)
        info = {"id": CUSTOM + slug, "label": slug, "builtin": False}
        if enhance:
            try:
                info.update(self.enhance(dest))
            except SoundError:
                pass  # tetap simpan versi tanpa penguatan
        return {**info, "duration_s": wav_duration(dest), "size": dest.stat().st_size}

    def delete(self, sound_id: str) -> None:
        if not sound_id.startswith(CUSTOM):
            raise SoundError("suara bawaan tidak bisa dihapus")
        p = self.resolve(sound_id)
        if p is None:
            raise SoundError("suara tidak ditemukan")
        p.unlink()
