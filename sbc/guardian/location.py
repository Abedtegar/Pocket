"""Memilih lokasi: HP anak selama dekat vest, selain itu GPS vest (docs/RANCANGAN_HP_ANAK_DAN_SUARA.md bagian 3.4).

Masukan: state `gps_vest` (sensors/gps.py) dan `child` (child.py). Hasilnya ditulis ke state `gps`, yang dibaca
aturan, event, Telegram, dan peta. Tidak ada sumber yang segar -> lokasi terakhir dipertahankan dengan fix=False.
"""
from __future__ import annotations

import time

PHONE_STALE_S = 45.0    # HP diam melapor tiap 20 s; dua laporan boleh hilang satu


def stale_s(cfg, src: str | None) -> float:
    if src == "phone":
        return float(cfg.get("child.stale_s", PHONE_STALE_S))
    return float(cfg.get("gps.stale_s", 30))


def choose(vest: dict, child: dict, now: float, cfg) -> dict | None:
    """{"src", "lat", "lon", "fix_ts", "acc_m"} atau None bila tidak ada sumber yang segar."""
    def fresh(ts, src) -> bool:
        return ts is not None and now - ts <= stale_s(cfg, src)

    phone = None
    if child.get("near") and child.get("lat") is not None and fresh(child.get("fix_ts"), "phone"):
        phone = {"src": "phone", **{k: child[k] for k in ("lat", "lon", "fix_ts", "acc_m")}}
        if (phone["acc_m"] or 0) <= float(cfg.get("child.max_acc_m", 100)):
            return phone
    if vest.get("fix") and vest.get("lat") is not None and fresh(vest.get("fix_ts"), "gps"):
        return {"src": "gps", "lat": vest["lat"], "lon": vest["lon"], "fix_ts": vest["fix_ts"], "acc_m": None}
    return phone


class LocationPicker:
    def __init__(self, cfg, state):
        self.cfg = cfg
        self.state = state

    def update(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        vest, child = self.state.get("gps_vest"), self.state.get("child")
        best = choose(vest, child, now, self.cfg)
        self.state.update("gps", enabled=bool(self.cfg.get("gps.enabled", True)) or child.get("paired", False),
                          sats=vest.get("sats") or 0, hdop=vest.get("hdop"), fix=best is not None, **(best or {}))
