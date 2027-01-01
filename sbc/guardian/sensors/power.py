"""Monitor baterai vest dengan INA219 (I2C) + estimasi persen (plan.md 7.1a)."""
from __future__ import annotations

import asyncio
import logging
import statistics
import time
from collections import deque

log = logging.getLogger(__name__)

REG_CONFIG, REG_SHUNT, REG_BUS, REG_POWER, REG_CURRENT, REG_CALIB = 0, 1, 2, 3, 4, 5
# BRNG=32V, PGA=/8 (±320mV), BADC/SADC=12-bit, mode shunt+bus kontinu
CONFIG_32V = 0x399F


def pct_from_voltage(v_total: float, cells: int, curve: list[list[float]]) -> int:
    """Interpolasi linier tegangan per sel ke persen."""
    v = v_total / max(1, cells)
    pts = sorted(((float(a), float(b)) for a, b in curve), key=lambda p: p[0])
    if v <= pts[0][0]:
        return int(round(pts[0][1]))
    if v >= pts[-1][0]:
        return int(round(pts[-1][1]))
    for (v0, p0), (v1, p1) in zip(pts, pts[1:]):
        if v0 <= v <= v1:
            return int(round(p0 + (p1 - p0) * (v - v0) / (v1 - v0)))
    return 0


class INA219:
    def __init__(self, bus: int, address: int, shunt_ohm: float, max_current_a: float):
        from smbus2 import SMBus
        self.bus = SMBus(bus)
        self.addr = address
        self.current_lsb = max_current_a / 32768.0
        self.cal = int(0.04096 / (self.current_lsb * shunt_ohm))
        try:
            self._write(REG_CALIB, self.cal)
            self._write(REG_CONFIG, CONFIG_32V)
        except Exception:
            self.close()
            raise

    def _write(self, reg: int, value: int) -> None:
        self.bus.write_i2c_block_data(self.addr, reg, [(value >> 8) & 0xFF, value & 0xFF])

    def _read(self, reg: int) -> int:
        hi, lo = self.bus.read_i2c_block_data(self.addr, reg, 2)
        return (hi << 8) | lo

    def read(self) -> tuple[float, float]:
        """Return (tegangan bus V, arus A)."""
        self._write(REG_CALIB, self.cal)  # kalibrasi bisa hilang saat brown-out
        raw_bus = self._read(REG_BUS)
        voltage = (raw_bus >> 3) * 0.004
        raw_cur = self._read(REG_CURRENT)
        if raw_cur > 32767:
            raw_cur -= 65536
        return voltage, raw_cur * self.current_lsb

    def read_raw(self) -> dict:
        """Register mentah untuk diagnostik (tanpa skala ke kalibrasi)."""
        bus = self._read(REG_BUS)
        shunt = self._read(REG_SHUNT)
        if shunt > 32767:
            shunt -= 65536
        return {"reg_config": f"0x{self._read(REG_CONFIG):04x}", "reg_bus": f"0x{bus:04x}",
                "reg_calib": f"0x{self._read(REG_CALIB):04x}", "bus_v": round((bus >> 3) * 0.004, 3),
                "shunt_mv": round(shunt * 0.01, 2), "cnvr": bool(bus & 0x2), "ovf": bool(bus & 0x1)}

    def close(self) -> None:
        self.bus.close()


class PowerMonitor:
    """Membaca INA219 tiap interval_s, menghitung median 30 s, publish ke bus topik 'power'."""

    def __init__(self, cfg, state, bus):
        self.cfg = cfg
        self.state = state
        self.bus = bus
        self.sensor: INA219 | None = None
        self._v: deque[tuple[float, float]] = deque()
        self._a: deque[tuple[float, float]] = deque()

    def _open(self) -> None:
        p = self.cfg.section("power")
        self.sensor = INA219(int(p.get("i2c_bus", 3)), int(p.get("address", 0x40)),
                             float(p.get("shunt_ohm", 0.1)), float(p.get("max_current_a", 3.2)))
        log.info("INA219 siap di i2c-%s alamat 0x%02x", p.get("i2c_bus"), int(p.get("address", 0x40)))

    def _read(self) -> tuple[float, float, bool]:
        fake = self.cfg.get("power.fake_voltage")
        if fake is not None:
            return float(fake), 0.8, True
        if self.sensor is None:
            self._open()
        v, a = self.sensor.read()
        try:
            raw = self.sensor.read_raw()
        except Exception as e:  # diagnostik saja, jangan ganggu pembacaan utama
            raw = {"error": str(e)}
        p = self.cfg.section("power")
        self.state.update("raw", power={"i2c_bus": p.get("i2c_bus"), "address": hex(int(p.get("address", 0x40))),
                                        "current_a": round(a, 4), **raw, "ts": time.time()})
        return v, a, False

    def sample(self) -> dict | None:
        p = self.cfg.section("power")
        try:
            v, a, fake = self._read()
        except Exception as e:
            log.warning("INA219 gagal dibaca: %s", e)
            self.state.update("raw", power={"i2c_bus": p.get("i2c_bus"), "error": str(e), "ts": time.time()})
            if self.sensor is not None:     # tanpa ini tiap kegagalan meninggalkan satu berkas terbuka, lalu semuanya ikut macet
                self.sensor.close()
                self.sensor = None
            self.state.update("power", level="unknown")
            return None
        now = time.time()
        cells = max(1, int(p.get("cells", 1)))
        v_min, v_max = float(p.get("valid_min_v_per_cell", 2.5)), float(p.get("valid_max_v_per_cell", 4.5))
        if not v_min * cells <= v <= v_max * cells:
            # INA219 tidak mengukur baterai (VIN tak tersambung, salah bus/alamat, wiring) -> jangan dipakai
            # untuk alarm atau shutdown. Tanpa pemeriksaan ini, 0 V terbaca sebagai baterai 0 % -> shutdown.
            if not getattr(self, "_invalid_logged", False):
                log.error("INA219 membaca %.2f V (di luar %.1f-%.1f V untuk %d sel): diabaikan, cek wiring",
                          v, v_min * cells, v_max * cells, cells)
                self._invalid_logged = True
            self._v.clear()
            self._a.clear()
            self.state.update("power", enabled=True, voltage=round(v, 3), level="invalid", ts=now)
            return None
        self._invalid_logged = False
        src = ("fake", v) if fake else ("real", None)
        if src != getattr(self, "_src", None):
            # sumber berubah (mis. nilai palsu diganti saat uji) -> jangan campur dengan riwayat lama
            self._v.clear()
            self._a.clear()
            self._src = src
        self._v.append((now, v))
        self._a.append((now, a))
        while self._v and now - self._v[0][0] > 30:
            self._v.popleft()
        while self._a and now - self._a[0][0] > 60:
            self._a.popleft()
        v_med = statistics.median(x for _, x in self._v)
        a_avg = sum(x for _, x in self._a) / len(self._a)
        # moving average untuk tampilan (log/web/DB) agar tidak naik-turun; deque _v hanya simpan 30 s
        win = min(30.0, max(0.0, float(p.get("avg_window_s", 10))))
        v_ma = statistics.fmean(x for t, x in self._v if now - t <= win)
        a_ma = statistics.fmean(x for t, x in self._a if now - t <= win)
        pct = pct_from_voltage(v_med, int(p.get("cells", 1)), p.get("curve"))
        cap = float(p.get("capacity_mah", 0) or 0)
        remaining_h = None
        if cap > 0 and a_avg > 0.01:
            remaining_h = round((cap / 1000.0) * pct / 100.0 / a_avg, 2)
        if pct < float(p.get("critical_pct", 8)):
            level = "critical"
        elif pct < float(p.get("low_pct", 20)):
            level = "low"
        else:
            level = "normal"
        data = {"voltage": round(v_ma, 3), "voltage_median": round(v_med, 3), "current_a": round(a_ma, 3),
                "power_w": round(v_ma * a_ma, 2), "voltage_raw": round(v, 3), "current_raw": round(a, 4),
                "pct": pct, "level": level, "remaining_h": remaining_h,
                "fake": fake, "ts": now}
        self.state.update("power", enabled=True, **{k: data[k] for k in
                          ("voltage", "current_a", "power_w", "pct", "level", "remaining_h", "fake", "ts")})
        if len(self._v) < int(p.get("min_samples", 10)):
            return None  # median belum stabil (mis. baru start) -> belum boleh memicu alarm/shutdown
        return data

    async def run(self) -> None:
        while True:
            data = await asyncio.to_thread(self.sample)
            if data:
                self.bus.publish("power", data)
            await asyncio.sleep(float(self.cfg.get("power.interval_s", 2)))
