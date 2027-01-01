"""Status terkini sistem yang dibagi antar thread (dibaca API, LED, rules)."""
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
            "glasses": {
                "online": False,        # status gabungan (LWT + timeout)
                "lwt_online": None,     # nilai terakhir glasses/online
                "last_status": None,    # time.time() pesan status terakhir
                "last_hr": None,
                "batt_mv": None, "rssi": None, "uptime": None, "heap": None, "cam_ok": None,
                "offline_reason": None,
            },
            "stream": {"connected": False, "fps": 0.0, "last_frame": None, "width": None, "height": None},
            "camera": {"esp_state": None},
            "hr": {"bpm": 0, "finger": False, "ir": None, "ts": None},
            "gps": {"enabled": False, "fix": False, "lat": None, "lon": None, "sats": 0,
                    "hdop": None, "fix_ts": None, "last_sentence": None},
            "power": {"enabled": False, "voltage": None, "current_a": None, "power_w": None,
                      "pct": None, "level": "unknown", "remaining_h": None, "fake": False, "ts": None},
            "vision": {"enabled": False, "model_ok": False, "fps": 0.0, "latency_ms": {},
                       "detections": [], "paused": False, "error": None},
            "led": {"color": "off", "pattern": "solid"},
            "net": {"internet": False, "checked": None, "latency_ms": None},
            "modem": {"configured": False, "ok": False, "error": None, "signal_dbm": None, "bars": 0,
                      "carrier": None, "lte_online": None, "sim_ok": None, "ts": None},
            "speed": {"running": False, "down_mbps": None, "up_mbps": None, "error": None, "ts": None},
            "alarm": {"active": False, "last_event": None},
            "recorder": {"active": False, "session": None, "frames": 0, "fps": 0.0},
            "mqtt": {"connected": False},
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
