"""Info host Orange Pi: suhu CPU, beban, RAM (dipakai status API dan rem termal vision)."""
from __future__ import annotations

import glob
import os

_CPU_ZONE: str | None = None


def _cpu_zone() -> str | None:
    """Cari thermal zone CPU (H618: 'cpu-thermal'); fallback zona pertama."""
    global _CPU_ZONE
    if _CPU_ZONE is None:
        zones = sorted(glob.glob("/sys/class/thermal/thermal_zone*"))
        for z in zones:
            try:
                if "cpu" in open(f"{z}/type").read().lower():
                    _CPU_ZONE = z
                    break
            except OSError:
                pass
        else:
            _CPU_ZONE = zones[0] if zones else ""
    return _CPU_ZONE or None


def host_stats() -> dict:
    out = {"cpu_temp_c": cpu_temp_c(), "load1": None, "cpus": os.cpu_count(), "mem_used_pct": None}
    try:
        out["load1"] = round(os.getloadavg()[0], 2)
    except OSError:
        pass
    try:
        mem = {}
        for line in open("/proc/meminfo"):
            k, v = line.split(":", 1)
            mem[k] = int(v.split()[0])
        out["mem_used_pct"] = round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]))
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        pass
    return out


def cpu_temp_c() -> float | None:
    z = _cpu_zone()
    if not z:
        return None
    try:
        return round(int(open(f"{z}/temp").read()) / 1000, 1)
    except (OSError, ValueError):
        return None
