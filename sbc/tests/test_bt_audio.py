import subprocess

from guardian.outputs import bt_audio
from guardian.outputs.bt_audio import BtAudio

MAC = "2A:6B:A7:97:68:20"
SINK = "bluez_sink.2A_6B_A7_97_68_20.a2dp_sink"


def fake(monkeypatch, connected=True, connect_ok=True, sink_present=True, default="alsa_output.codec"):
    st = {"connected": connected, "default": default, "calls": []}

    def run(cmd, **kw):
        st["calls"].append(cmd)
        out = ""
        if cmd[:2] == ["bluetoothctl", "info"]:
            out = f"Device {MAC}\n\tConnected: {'yes' if st['connected'] else 'no'}\n"
        elif "connect" in cmd:
            st["connected"] = connect_ok
            out = "Connection successful\n" if connect_ok else "Failed to connect\n"
        elif cmd[:4] == ["pactl", "list", "short", "sinks"]:
            out = "0\talsa_output.codec\tmodule-alsa-card.c\n"
            if sink_present and st["connected"]:
                out += f"3\t{SINK}\tmodule-bluez5-device.c\n"
        elif cmd[:2] == ["pactl", "get-default-sink"]:
            out = st["default"] + "\n"
        elif cmd[:2] == ["pactl", "set-default-sink"]:
            st["default"] = cmd[2]
        return subprocess.CompletedProcess(cmd, 0, out, "")

    monkeypatch.setattr(bt_audio.subprocess, "run", run)
    monkeypatch.setattr(bt_audio.time, "sleep", lambda s: None)
    return st


def test_sets_default_sink(monkeypatch):
    st = fake(monkeypatch)
    r = BtAudio(MAC).ensure()
    assert r["ok"] and r["sink"] == SINK and st["default"] == SINK
    assert not any("connect" in c for c in st["calls"])


def test_reconnects_when_disconnected(monkeypatch):
    st = fake(monkeypatch, connected=False)
    r = BtAudio(MAC).ensure(connect=True)
    assert r["ok"] and any("connect" in c for c in st["calls"])


def test_no_connect_when_disabled(monkeypatch):
    st = fake(monkeypatch, connected=False)
    r = BtAudio(MAC).ensure(connect=False)
    assert not r["ok"] and "tidak tersambung" in r["error"]
    assert not any("connect" in c for c in st["calls"])


def test_connect_fails(monkeypatch):
    fake(monkeypatch, connected=False, connect_ok=False)
    r = BtAudio(MAC).ensure()
    assert not r["ok"] and not r["connected"]


def test_sink_missing(monkeypatch):
    fake(monkeypatch, sink_present=False)
    r = BtAudio(MAC).ensure()
    assert not r["ok"] and "sink A2DP" in r["error"]


def test_keepalive_follows_bt_sink(monkeypatch):
    """Keepalive membuka stream ke sink BT saat siap, menutupnya saat BT putus, membuka lagi saat kembali."""
    import threading
    import time
    from guardian.outputs.bt_audio import BtKeepalive

    started = []

    class Proc:
        def __init__(self, cmd, env=None, **kw):
            started.append(env["PULSE_SINK"])
            self.stdin = self
            self.killed = False

        def write(self, b):
            time.sleep(0.01)

        def flush(self):
            pass

        def poll(self):
            return -9 if self.killed else None

        def kill(self):
            self.killed = True

        def wait(self, timeout=None):
            return -9

    monkeypatch.setattr(bt_audio.subprocess, "Popen", Proc)
    bt = BtAudio(MAC)
    bt.status = {"ok": False, "sink": None}
    ka = BtKeepalive(bt, level_lsb=1, check_s=0.05)
    ka.start()

    def wait_for(cond):
        t0 = time.time()
        while not cond() and time.time() - t0 < 3:
            time.sleep(0.02)
        assert cond()

    time.sleep(0.2)
    assert started == [] and not ka.status["running"]
    bt.status = {"ok": True, "sink": SINK}
    wait_for(lambda: ka.status["running"] and started == [SINK])
    bt.status = {"ok": False, "sink": None, "error": "putus"}
    wait_for(lambda: not ka.status["running"])
    bt.status = {"ok": True, "sink": SINK}
    wait_for(lambda: started == [SINK, SINK])
    ka.stop()
    ka.join(2)
    assert not ka.is_alive()
