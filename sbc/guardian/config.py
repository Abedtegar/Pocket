"""Memuat config.yaml + .env dan menyediakan akses thread-safe.

Nilai yang boleh diubah dari web (lihat EDITABLE) disimpan di tabel `settings`
dengan key `config_overrides` dan di-merge di atas config.yaml saat start.
"""
from __future__ import annotations

import copy
import os
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent  # folder sbc/

# Bagian config yang boleh diubah lewat PUT /api/settings: section -> daftar key
EDITABLE: dict[str, list[str]] = {
    "heart_rate": ["high_bpm", "low_bpm", "sustain_s", "require_finger"],
    "vision": ["conf", "iou", "temporal_n", "temporal_m", "max_fps", "classes"],
    "alerts": ["cooldown_s"],
    "power": ["low_pct", "critical_pct", "shutdown_pct", "capacity_mah", "fake_voltage"],
    "camera": ["offline_timeout_s"],
    "band": ["offline_timeout_s"],
    "gps": ["stale_s"],
    "speaker": ["volume_pct"],
    "mic": ["enabled", "sensitivity"],
    "child": ["parent_phone"],
}
CHOICES = {"mic.sensitivity": ("normal", "ramai", "mati")}
RANGES = {
    "heart_rate.high_bpm": (60, 220), "heart_rate.low_bpm": (20, 100), "heart_rate.sustain_s": (1, 120),
    "vision.conf": (0.05, 0.95), "vision.iou": (0.05, 0.95), "vision.temporal_n": (1, 10), "vision.temporal_m": (1, 20),
    "vision.max_fps": (0.5, 30), "alerts.cooldown_s": (0, 86400),
    "power.low_pct": (0, 100), "power.critical_pct": (0, 100), "power.shutdown_pct": (0, 100),
    "power.capacity_mah": (0, 100000), "power.fake_voltage": (0, 30), "speaker.volume_pct": (0, 100),
    "camera.offline_timeout_s": (5, 600), "band.offline_timeout_s": (5, 600), "gps.stale_s": (5, 600),
}
# pasangan yang terbalik = alarm terus-menerus: (kecil, besar, boleh sama)
ORDER = (("heart_rate.low_bpm", "heart_rate.high_bpm", False), ("power.critical_pct", "power.low_pct", False),
         ("power.shutdown_pct", "power.critical_pct", True), ("vision.temporal_n", "vision.temporal_m", True))
NULLABLE = ("power.fake_voltage", "speaker.volume_pct")     # null = tidak dipakai


def deep_merge(base: dict, extra: dict) -> dict:
    """Merge `extra` ke dalam `base` secara rekursif (mengubah base)."""
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def _coerce(value: Any, like: Any) -> Any:
    """Paksa tipe `value` mengikuti tipe nilai lama `like`."""
    if like is None:
        return value
    if isinstance(like, bool):
        if isinstance(value, str):
            return value.lower() in ("1", "true", "yes", "on")
        return bool(value)
    if isinstance(like, int) and not isinstance(like, bool):
        return int(float(value))
    if isinstance(like, float):
        return float(value)
    if isinstance(like, list) and isinstance(value, str):
        return [s.strip() for s in value.split(",") if s.strip()]
    if not isinstance(value, type(like)):
        raise TypeError(f"harus {type(like).__name__}")
    return value


class Config:
    def __init__(self, data: dict, base_dir: Path = BASE_DIR):
        self._data = data
        self._lock = threading.RLock()
        self.base_dir = base_dir
        self.tz = ZoneInfo(data.get("timezone", "Asia/Jakarta"))
        self.env = {
            "TELEGRAM_TOKEN": os.getenv("TELEGRAM_TOKEN", ""),
            "TELEGRAM_CHAT_ID": os.getenv("TELEGRAM_CHAT_ID", os.getenv("CHAT_ID", "")),
            "WEB_PASSWORD_HASH": os.getenv("WEB_PASSWORD_HASH", ""),
            "SESSION_SECRET": os.getenv("SESSION_SECRET", ""),
            "MODEM_USER": os.getenv("MODEM_USER", ""),
            "MODEM_PASSWORD": os.getenv("MODEM_PASSWORD", ""),
        }

    # ---- akses ----
    def get(self, path: str, default: Any = None) -> Any:
        with self._lock:
            node: Any = self._data
            for part in path.split("."):
                if not isinstance(node, dict) or part not in node:
                    return default
                node = node[part]
            return copy.deepcopy(node)

    def section(self, name: str) -> dict:
        return self.get(name, {}) or {}

    def as_dict(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._data)

    def set(self, path: str, value: Any) -> None:
        with self._lock:
            parts = path.split(".")
            node = self._data
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value

    def merge(self, partial: dict) -> None:
        with self._lock:
            deep_merge(self._data, copy.deepcopy(partial))

    def path(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else self.base_dir / p

    def now(self) -> datetime:
        return datetime.now(self.tz)

    def now_iso(self) -> str:
        return self.now().isoformat(timespec="seconds")

    # ---- settings yang bisa diubah dari web ----
    def editable_view(self) -> dict:
        out: dict = {}
        for sec, keys in EDITABLE.items():
            data = self.section(sec)
            out[sec] = {k: data.get(k) for k in keys}
        return out

    def validate_overrides(self, partial: dict) -> dict:
        """Saring dan konversi tipe; buang key yang tidak boleh diubah dan nilai yang tidak masuk akal."""
        return self.check_overrides(partial)[0]

    def check_overrides(self, partial: dict) -> tuple[dict, list[str]]:
        """(yang diterima, nama kolom yang ditolak)."""
        clean: dict = {}
        bad: list[str] = []
        for sec, values in (partial or {}).items():
            if sec not in EDITABLE or not isinstance(values, dict):
                bad.append(sec)
                continue
            for k, v in values.items():
                name = f"{sec}.{k}"
                try:
                    if k not in EDITABLE[sec]:
                        raise ValueError("tidak boleh diubah")
                    clean.setdefault(sec, {})[k] = self._check(name, v, self.get(name), bad)
                except (TypeError, ValueError, OverflowError):
                    bad.append(name)
        for pair in ORDER:
            bad += self._check_order(clean, *pair)
        return {sec: v for sec, v in clean.items() if v}, bad

    def _check_order(self, clean: dict, small: str, big: str, equal: bool) -> list[str]:
        """Kolom kiriman yang membuat `small` melewati `big`, dibuang dari `clean`."""
        sent = [n for n in (small, big) if n.split(".")[1] in clean.get(n.split(".")[0], {})]
        a, b = (clean[n.split(".")[0]][n.split(".")[1]] if n in sent else self.get(n) for n in (small, big))
        if not sent or a is None or b is None or a < b or (equal and a == b):
            return []
        for n in sent:
            del clean[n.split(".")[0]][n.split(".")[1]]
        return sent

    def _check(self, name: str, v: Any, old: Any, bad: list[str]) -> Any:
        if isinstance(old, dict) and isinstance(v, dict):
            out = {}
            for kk, vv in v.items():
                try:
                    if kk not in old:
                        raise ValueError("tidak dikenal")
                    out[kk] = self._in_range(name, _coerce(vv, old[kk]))
                except (TypeError, ValueError, OverflowError):
                    bad.append(f"{name}.{kk}")
            return out
        if name in NULLABLE and v in (None, ""):
            return None
        if v is None:
            raise ValueError("kosong")
        if name in CHOICES and v not in CHOICES[name]:
            raise ValueError("bukan pilihan yang ada")
        if name == "child.parent_phone":
            v = str(v).strip()
            if v and not re.fullmatch(r"\+?\d{6,15}", re.sub(r"[\s().-]", "", v)):       # tombol telepon di HP anak
                raise ValueError("bukan nomor telepon")
        v = _coerce(float(v) if name in RANGES and old is None else v, old)
        if name == "vision.classes" and (names := self.get("vision.names")):
            known = {str(n).lower(): n for n in names}
            if any(str(c).lower() not in known for c in v):     # salah tulis = alarm senjata mati tanpa ada yang tahu
                raise ValueError(f"kelas tidak dikenal; yang ada: {', '.join(known)}")
            v = [known[str(c).lower()] for c in v]
        return self._in_range(name, v)

    @staticmethod
    def _in_range(name: str, v: Any) -> Any:
        if name in RANGES and not RANGES[name][0] <= v <= RANGES[name][1]:      # NaN ikut ditolak
            raise ValueError("di luar batas")
        return v


def load_config(base_dir: Path = BASE_DIR, filename: str = "config.yaml") -> Config:
    load_dotenv(base_dir / ".env")
    with open(base_dir / filename, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return Config(data, base_dir)
