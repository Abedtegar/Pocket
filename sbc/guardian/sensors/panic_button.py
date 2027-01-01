"""Tombol panic fisik (GPIO, pull-up ke 3V3, tombol ke GND). Prioritas tertinggi.

Tipe tombol `panic.button_type`: "no" (normally open: ditekan = LOW) atau "nc" (normally closed: ditekan = HIGH).

Filter noise berlapis:
1. debounce kernel (`panic.debounce_ms`) membuang glitch sangat pendek;
2. konfirmasi: level "ditekan" harus stabil terus-menerus selama `panic.confirm_ms` (dicek tiap 5 ms);
   satu sampel saja "dilepas" -> dianggap noise dan dihitung di status (`noise_count`).
Satu tekanan = satu event; tombol harus dilepas (stabil) sebelum tekanan berikutnya dihitung.
Toggle: selama panggilan yang dinyalakan tombol ini masih menyala, tekanan BARU yang ditahan `panic.off_hold_ms` mematikannya.
Selain itu (mati, atau dibuka teriakan / HP anak) setiap tekanan berarti minta tolong.

Berjalan di thread sendiri; tekanan valid langsung memanggil callback (EventEngine.trigger_panic_threadsafe).
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

log = logging.getLogger(__name__)

SAMPLE_S = 0.005


def confirm_pressed(is_pressed: Callable[[], bool], confirm_s: float, stop: threading.Event | None = None,
                    sample_s: float = SAMPLE_S) -> bool:
    """True bila is_pressed() bernilai True terus-menerus selama confirm_s."""
    end = time.monotonic() + confirm_s
    while True:
        if not is_pressed():
            return False
        if time.monotonic() >= end:
            return True
        if stop is not None and stop.is_set():
            return False
        time.sleep(sample_s)


def wait_released(is_pressed: Callable[[], bool], release_s: float, stop: threading.Event) -> None:
    """Tunggu sampai tombol dilepas stabil selama release_s."""
    since = None
    while not stop.is_set():
        if is_pressed():
            since = None
        elif since is None:
            since = time.monotonic()
        elif time.monotonic() - since >= release_s:
            return
        time.sleep(0.02)


class PanicButton(threading.Thread):
    def __init__(self, chip: str, line: int, debounce_ms: int, on_press: Callable[[], None], state=None,
                 button_type: str = "no", confirm_ms: int = 100,
                 is_on: Callable[[], bool] = lambda: False, on_hold: Callable[[], None] = lambda: None, off_hold_ms: int = 2000):
        super().__init__(name="panic_button", daemon=True)
        self.chip, self.line = chip, line
        self.state = state
        self.debounce_ms = max(0, int(debounce_ms))
        self.confirm_s = max(0.01, confirm_ms / 1000.0)
        self.normally_closed = str(button_type).lower() == "nc"
        self.button_type = "nc" if self.normally_closed else "no"
        self.on_press = on_press
        self.is_on, self.on_hold, self.off_hold_s = is_on, on_hold, off_hold_ms / 1000
        self._stop = threading.Event()
        self.noise_count = 0
        self.press_count = 0
        self.last_press: float | None = None

    def stop(self) -> None:
        self._stop.set()

    def _status(self, **kw) -> None:
        if self.state is None:
            return
        self.state.update("panic", enabled=True, type=self.button_type, noise_count=self.noise_count,
                          press_count=self.press_count, last_press=self.last_press, **kw)
        self.state.update("raw", panic={"chip": self.chip, "line": self.line, "type": self.button_type,
                                        "noise_count": self.noise_count, "ts": time.time(), **kw})

    def run(self) -> None:
        from ..hw_gpio import InputButton
        while not self._stop.is_set():
            try:
                btn = InputButton(self.chip, self.line, normally_closed=self.normally_closed,
                                  debounce_ms=self.debounce_ms)
            except Exception as e:
                log.error("panic button gagal dibuka (%s line %s): %s", self.chip, self.line, e)
                self._status(ok=False, pressed=None, level=None, error=str(e))
                self._stop.wait(10)
                continue
            log.info("panic button siap di %s line %d (tipe %s, konfirmasi %d ms, debounce %d ms)",
                     self.chip, self.line, self.button_type.upper(), self.confirm_s * 1000, self.debounce_ms)
            try:
                if btn.is_pressed():
                    # saat start terbaca "ditekan": kemungkinan tipe tombol salah -> tunggu dilepas dulu
                    log.warning("panic button terbaca DITEKAN saat start; cek panic.button_type (sekarang %s)",
                                self.button_type)
                    self._status(ok=True, pressed=True, level=int(btn.level_high()), error=None)
                    wait_released(btn.is_pressed, 0.5, self._stop)
                while not self._stop.is_set():
                    edge = btn.wait_edge(1.0)
                    pressed = btn.is_pressed()
                    self._status(ok=True, pressed=pressed, level=int(btn.level_high()), error=None)
                    if not edge or not pressed:
                        continue
                    if not confirm_pressed(btn.is_pressed, self.confirm_s, self._stop):
                        self.noise_count += 1
                        log.info("panic button: pulsa < %d ms dibuang sebagai noise (total %d)",
                                 self.confirm_s * 1000, self.noise_count)
                        self._status(ok=True, pressed=False, level=int(btn.level_high()), error=None)
                        continue
                    self.press_count += 1
                    self.last_press = time.time()
                    log.warning("PANIC BUTTON ditekan")
                    self._status(ok=True, pressed=True, level=int(btn.level_high()), error=None)
                    try:
                        if not self.is_on():
                            self.on_press()
                        elif confirm_pressed(btn.is_pressed, self.off_hold_s, self._stop):
                            log.warning("PANIC BUTTON ditahan: panggilan darurat dimatikan")
                            self.on_hold()
                    except Exception:
                        log.exception("callback panic gagal")
                    wait_released(btn.is_pressed, 0.1, self._stop)  # satu tekanan = satu event
                    self._status(ok=True, pressed=False, level=int(btn.level_high()), error=None)
            except Exception as e:
                log.exception("panic button error, membuka ulang")
                self._status(ok=False, pressed=None, level=None, error=str(e))
                self._stop.wait(1)
            finally:
                try:
                    btn.close()
                except Exception:
                    pass
