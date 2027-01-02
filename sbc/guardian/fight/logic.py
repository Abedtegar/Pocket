"""Aturan perkelahian tanpa thread dan tanpa jam sendiri: semua waktu adalah detik monotonic dari pemanggil.

Hasil model -> satu skor per detik (SecondScore) -> 3 dari 5 detik (FightFilter) -> catatan `fight`, lalu alarm bila ada
tanda bahaya lain (FightFusion). Alarm teriakan punya aturan sendiri di audio/monitor.py.
"""
from __future__ import annotations

import math


class SecondScore:
    """Rata-rata peluang dalam tiap detik."""

    def __init__(self, gap_s: float = 1.0):
        self.gap_s = gap_s
        self.clear()

    def clear(self) -> None:
        self._sec: int | None = None
        self._start = 0.0
        self._last = 0.0
        self._probs: list[float] = []

    def add(self, t: float, prob: float) -> tuple[float, float] | None:
        """(waktu gambar pertama detik itu, skor) begitu gambar pertama dari detik berikutnya datang."""
        out, sec = None, math.floor(t)
        if self._sec is not None and t - self._last > self.gap_s:
            self._sec = None
        if sec != self._sec:
            if self._sec is not None:
                out = self._start, sum(self._probs) / len(self._probs)
            self._sec, self._start, self._probs = sec, t, []
        self._last = t
        self._probs.append(prob)
        return out


class FightFilter:
    def __init__(self) -> None:
        self.hits: list[float] = []

    def add(self, t: float, score: float, threshold: float, need: int, window: int) -> float | None:
        """Awal perkelahian (detik pertama yang skornya tinggi) bila `need` dari `window` detik terakhir tinggi."""
        self.hits = [s for s in self.hits if math.floor(s) > math.floor(t) - window]
        if score >= threshold:
            self.hits.append(t)
        return self.hits[0] if score >= threshold and len(self.hits) >= need else None


class FightFusion:
    """Perkelahian + tanda bahaya lain dalam `window_s`, sebelum atau sesudahnya, menjadi satu alarm."""

    def __init__(self, window_s: float = 30.0):
        self.window_s = window_s
        self.fight_at: float | None = None          # perkelahian yang masih menunggu tanda lain
        self.signs: dict[str, float] = {}

    def fight(self, now: float) -> None:
        self.fight_at = now

    def sign(self, name: str, now: float) -> None:
        """`scream`, `hr`, atau `weapon`."""
        self.signs[name] = now

    def update(self, now: float, emergency_at: float | None = None) -> str | None:
        """Nama tanda = bunyikan alarm. "join" = perkelahian ini milik panggilan darurat yang sudah ada (`emergency_at`).

        Sesudah salah satunya, perkelahian itu selesai: satu kejadian tidak membunyikan dua alarm."""
        if self.fight_at is None:
            return None
        if now - self.fight_at > self.window_s:
            self.fight_at = None
            return None
        if emergency_at is not None and now - emergency_at <= self.window_s:
            out = "join"
        else:
            out = next((n for n, t in self.signs.items() if abs(t - self.fight_at) <= self.window_s), None)
        if out:
            self.fight_at = None
        return out
