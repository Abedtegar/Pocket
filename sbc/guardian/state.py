"""Status terkini sistem yang dibagi antar thread (dibaca API, rules, otomasi)."""
from __future__ import annotations

import copy
import threading
import time
from typing import Any

HR_STALE_S = 30.0  # detak lebih tua dari ini bukan detak saat ini (sama dengan HR_STALE_S di web/app.js)


class State:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started = time.time()
        self._d: dict[str, dict[str, Any]] = {
            "stream": {"connected": False, "fps": 0.0, "last_frame": None, "width": None, "height": None},
            "camera": {"online": False, "offline_reason": None, "esp_state": None, "last_status": None,
                       "uptime": None, "heap": None, "cam_ok": None, "dropped": None, "fw": None},
            "band": {"enabled": False, "online": False, "offline_reason": None, "connected": False,
                     "last_data": None, "rssi": None, "batt_pct": None, "fw": None},
            "hr": {"bpm": 0, "finger": False, "ir": None, "ts": None},
            "gps": {"enabled": False, "fix": False, "lat": None, "lon": None, "sats": 0,
                    "hdop": None, "fix_ts": None, "src": None, "acc_m": None},  # lokasi terpilih (location.py)
            "gps_vest": {"fix": False, "lat": None, "lon": None, "sats": 0,     # pembaca GPS vest
                         "hdop": None, "fix_ts": None, "last_sentence": None},
            "child": {"paired": False, "name": None, "near": False, "near_via": None, "last_seen": None,
                      "lat": None, "lon": None, "acc_m": None, "fix_ts": None, "battery": None, "beacon": None},
            "mic": {"enabled": False, "live": False, "hw_ok": None, "dropped": None, "lost_ms": 0,
                    "listening": False, "listen_since": None, "model_ok": False, "word_ok": False, "error": None,
                    "level_db": None, "noise_db": None},
            "power": {"enabled": False, "voltage": None, "current_a": None, "power_w": None,
                      "pct": None, "level": "unknown", "remaining_h": None, "fake": False, "ts": None},
            "vision": {"enabled": False, "model_ok": False, "fps": 0.0, "latency_ms": {},
                       "detections": [], "paused": False, "error": None, "thermal_throttled": False,
                       "thermal_level": 0.0, "saving": False,
                       "assist": {"mode": "off", "name": None, "reason": ""}},   # HP membantu YOLO (vision/assist.py)
            "fight": {"mode": "mati", "active": False, "why": None, "prob": None, "fps": 0.0, "ms": None},  # fight/monitor.py
            "net": {"internet": False, "checked": None, "latency_ms": None},
            "modem": {"configured": False, "ok": False, "error": None, "signal_dbm": None, "bars": 0,
                      "carrier": None, "lte_online": None, "sim_ok": None, "ts": None},
            "speed": {"running": False, "down_mbps": None, "up_mbps": None, "error": None, "ts": None},
            "alarm": {"active": False, "last_event": None},
            "recorder": {"active": False, "session": None, "frames": 0, "fps": 0.0},
            "talk": {"active": False, "since": None},
            "panic": {"enabled": False, "ok": None, "pressed": None, "level": None, "type": None,
                      "noise_count": 0, "press_count": 0, "last_press": None, "error": None},
        }

    def update(self, section: str, **kw: Any) -> None:
        with self._lock:
            self._d.setdefault(section, {}).update(kw)

    def get(self, section: str) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._d.get(section, {}))

    def value(self, section: str, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._d.get(section, {}).get(key, default)

    def live_hr(self, max_age_s: float = HR_STALE_S) -> dict[str, Any] | None:
        """Data detak bila masih baru; None bila belum pernah ada atau basi (sensor mati/putus)."""
        hr = self.get("hr")
        ts = hr.get("ts")
        return hr if ts is not None and time.time() - ts <= max_age_s else None

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._d)
