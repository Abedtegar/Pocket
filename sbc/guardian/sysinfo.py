"""Info host Orange Pi: suhu, kecepatan, dan beban CPU, RAM (status API, rem termal vision); batas kecepatan CPU."""
from __future__ import annotations

import glob
import logging
import os
import socket

log = logging.getLogger(__name__)

CPUFREQ = "/sys/devices/system/cpu/cpufreq"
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


def notify_systemd(text: str) -> None:
    """Kirim ke pengawas systemd (WatchdogSec di guardian.service). Diam saja bila tidak dijalankan systemd."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if addr:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect("\0" + addr[1:] if addr[0] == "@" else addr)
            s.sendall(text.encode())


def host_stats() -> dict:
    out = {"cpu_temp_c": cpu_temp_c(), "load1": None, "cpu_mhz": cpu_mhz(),
           "cpus": os.cpu_count(), "mem_used_pct": None}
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


def cpu_mhz() -> int | None:
    try:
        return max(int(open(f).read()) // 1000 for f in glob.glob(f"{CPUFREQ}/policy*/scaling_cur_freq"))
    except (OSError, ValueError):
        return None


def limit_cpu(max_mhz) -> None:
    """Batasi kecepatan CPU supaya suhu stabil; None = kecepatan penuh.

    Dipilih frekuensi terbesar yang tersedia dan tidak melebihi max_mhz. Izin tulis diberikan unit systemd
    (ExecStartPre di guardian.service); tanpa izin hanya dicatat dan program tetap jalan.
    """
    policies = glob.glob(f"{CPUFREQ}/policy*")
    if not policies and max_mhz:
        log.warning("batas CPU dilewati: cpufreq tidak tersedia")
    for p in policies:
        try:
            full = int(open(f"{p}/cpuinfo_max_freq").read())
            target = full
            if max_mhz:
                want = int(float(max_mhz) * 1000)
                try:
                    avail = [int(v) for v in open(f"{p}/scaling_available_frequencies").read().split()]
                except OSError:
                    avail = []
                target = max([f for f in avail if f <= want] or ([min(avail)] if avail else [min(want, full)]))
            if int(open(f"{p}/scaling_max_freq").read()) != target:
                with open(f"{p}/scaling_max_freq", "w") as f:
                    f.write(str(target))
            log.info("batas kecepatan CPU: %d MHz (maksimal %d)", target // 1000, full // 1000)
        except (OSError, ValueError) as e:
            log.warning("batas CPU tidak terpasang: %s (jalankan ulang deploy/setup_arch.sh)", e)
