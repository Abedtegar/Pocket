import threading
import time

from guardian.sensors.panic_button import confirm_pressed, wait_released


def seq_reader(values):
    it = iter(values)
    last = [values[-1]]

    def read():
        try:
            last[0] = next(it)
        except StopIteration:
            pass
        return last[0]
    return read


def test_confirm_rejects_short_glitch():
    # noise: "ditekan" beberapa sampel lalu kembali -> bukan tekanan
    assert not confirm_pressed(seq_reader([True, True, True, False, True]), 0.1, sample_s=0.001)


def test_confirm_accepts_stable_press():
    assert confirm_pressed(lambda: True, 0.03, sample_s=0.001)


def test_confirm_stops_on_stop_event():
    ev = threading.Event()
    ev.set()
    assert not confirm_pressed(lambda: True, 5.0, ev, sample_s=0.001)


def test_wait_released_needs_stable_release():
    t0 = time.monotonic()
    # dilepas sebentar, ditekan lagi (pantulan), lalu dilepas stabil
    reader = seq_reader([True, False, True] + [False] * 100)
    wait_released(reader, 0.05, threading.Event())
    assert time.monotonic() - t0 >= 0.05


def test_input_button_no_nc_logic(monkeypatch):
    from guardian import hw_gpio

    class Fake(hw_gpio.InputButton):
        def __init__(self, nc, high):
            self.normally_closed, self._high = nc, high

        def level_high(self):
            return self._high

    assert Fake(nc=False, high=False).is_pressed()   # NO: LOW = ditekan
    assert not Fake(nc=False, high=True).is_pressed()
    assert Fake(nc=True, high=True).is_pressed()     # NC: HIGH = ditekan (kontak terbuka)
    assert not Fake(nc=True, high=False).is_pressed()
