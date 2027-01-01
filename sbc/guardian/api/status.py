"""Bentuk JSON status terkini (dipakai GET /api/status dan WebSocket)."""
from __future__ import annotations

import time

from ..sysinfo import host_stats


def _age(ts):
    return None if ts is None else round(time.time() - ts, 1)


def build_status(ctx) -> dict:
    st = ctx.state.snapshot()
    cam, band, s, hr, gps, pw, v = st["camera"], st["band"], st["stream"], st["hr"], st["gps"], st["power"], st["vision"]
    return {
        "time": ctx.cfg.now_iso(),
        "camera": {k: cam[k] for k in ("online", "offline_reason", "uptime", "heap", "cam_ok", "dropped", "fw")}
        | {"status_age_s": _age(cam["last_status"])},
        "band": {k: band[k] for k in ("enabled", "online", "offline_reason", "rssi", "batt_pct", "fw")}
        | {"data_age_s": _age(band["last_data"])},
        "stream": {"connected": s["connected"], "fps": s["fps"], "frame_age_s": _age(s["last_frame"])},
        "hr": {"bpm": hr["bpm"], "finger": hr["finger"], "age_s": _age(hr["ts"])},
        "gps": {"enabled": ctx.cfg.get("gps.enabled", True), "fix": gps["fix"], "lat": gps["lat"],
                "lon": gps["lon"], "sats": gps["sats"], "hdop": gps["hdop"], "fix_age_s": _age(gps["fix_ts"])},
        "power": {k: pw.get(k) for k in ("enabled", "voltage", "current_a", "power_w", "pct", "level",
                                         "remaining_h", "fake")},
        "vision": {"enabled": v["enabled"], "model_ok": v["model_ok"], "fps": v["fps"],
                   "latency_ms": v["latency_ms"], "detections": v["detections"], "paused": v["paused"],
                   "error": v["error"], "thermal_throttled": v["thermal_throttled"], "saving": v["saving"]},
        "panic": {"enabled": ctx.cfg.get("panic.enabled", True), "ok": st["panic"]["ok"],
                  "pressed": st["panic"]["pressed"], "type": st["panic"]["type"],
                  "noise_count": st["panic"]["noise_count"], "press_count": st["panic"]["press_count"],
                  "last_press_age_s": _age(st["panic"]["last_press"]), "error": st["panic"]["error"]},
        "internet": st["net"]["internet"],
        # hanya untuk dashboard lama (/lama/); hapus bersama web/lama
        "glasses": {"online": cam["online"], "offline_reason": cam["offline_reason"]},
        "mqtt": cam["online"], "led": {"color": "off", "pattern": "-"},
        "net": {"latency_ms": st["net"]["latency_ms"],
                "modem": {k: v for k, v in st["modem"].items() if k != "ts"},
                "speed": {**{k: v for k, v in st["speed"].items() if k != "ts"}, "age_s": _age(st["speed"]["ts"])}},
        "alarm": st["alarm"],
        "recorder": st["recorder"],
        "talk": {"active": st["talk"]["active"], "seconds": _age(st["talk"]["since"])},
        "host": host_stats(),
        "camera_preset": ctx.camera.active_preset if ctx.camera else None,
    }
