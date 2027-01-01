"""Pemutar suara arahan lewat aplay dengan antrean prioritas.

Suara berprioritas lebih tinggi (mis. panic) menyela suara yang sedang diputar.
Volume disetel lewat amixer sebelum tiap pemutaran (`speaker.volume_pct`), sehingga tetap benar walau
speaker USB dicabut-colok atau state ALSA tidak tersimpan.
"""
from __future__ import annotations

import itertools
import logging
import queue
import re
import subprocess
import threading
import time
import wave
from io import BytesIO
from pathlib import Path

log = logging.getLogger(__name__)

# urutan kontrol mixer yang dicoba bila speaker.mixer_control tidak diisi
PREFERRED_CONTROLS = ("Speaker", "PCM", "Master", "Headphone", "Line Out")
CARDS_FILE = Path("/proc/asound/cards")


def card_of(device: str) -> str | None:
    """Ambil kartu ALSA dari nama device: 'plughw:CARD=Device,DEV=0' -> 'Device', 'hw:3,0' -> '3'.

    None = kartu default (mis. device 'default').
    """
    m = re.search(r"CARD=([^,]+)", device)
    if m:
        return m.group(1)
    m = re.match(r"^(?:plug)?hw:(\w+)", device)
    return m.group(1) if m else None


def pick_control(scontents: str, preferred: tuple[str, ...] = PREFERRED_CONTROLS) -> str | None:
    """Pilih kontrol mixer playback dari keluaran `amixer scontents`."""
    playback: list[str] = []
    name = None
    for line in scontents.splitlines():
        m = re.match(r"Simple mixer control '([^']+)',\d+", line)
        if m:
            name = m.group(1)
        elif name and "Capabilities:" in line and "pvolume" in line.split(":", 1)[1].split():
            playback.append(name)
    for p in preferred:
        if p in playback:
            return p
    return playback[0] if playback else None


def with_preroll(path: str, preroll_ms: int) -> bytes | None:
    """WAV `path` diawali hening `preroll_ms` (agar amplifier sempat aktif). None = putar file apa adanya."""
    if preroll_ms <= 0:
        return None
    try:
        with wave.open(path, "rb") as r:
            params = r.getparams()
            frames = r.readframes(r.getnframes())
        silence = b"\0" * (int(params.framerate * preroll_ms / 1000) * params.nchannels * params.sampwidth)
        buf = BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(params.nchannels)
            w.setsampwidth(params.sampwidth)
            w.setframerate(params.framerate)
            w.writeframes(silence + frames)
        return buf.getvalue()
    except (wave.Error, EOFError, OSError) as e:
        log.debug("pre-roll dilewati untuk %s: %s", path, e)
        return None


def parse_volume(sget: str) -> int | None:
    m = re.search(r"\[(\d+)%\]", sget)
    return int(m.group(1)) if m else None


class Speaker(threading.Thread):
    def __init__(self, device: str, sounds_dir: Path, enabled: bool = True,
                 volume_pct: int | None = None, mixer_control: str | None = None, library=None,
                 preroll_ms: int = 0, card: str | None = None):
        super().__init__(name="speaker", daemon=True)
        self.device = device
        self.card = card or card_of(device)  # device ber-alias (mis. 'guardian') perlu nama kartu eksplisit
        self.sounds_dir = sounds_dir
        self.enabled = enabled
        self.volume_pct = volume_pct
        self.mixer_control = mixer_control
        self.library = library  # SoundLibrary | None: ID suara bawaan + kustom
        self.preroll_ms = int(preroll_ms or 0)  # hening di awal tiap suara (amplifier memotong awal suara)
        self.last: dict = {}  # hasil pemutaran terakhir (diagnostik)
        self._q: queue.PriorityQueue = queue.PriorityQueue(maxsize=20)
        self._seq = itertools.count()
        self._proc: subprocess.Popen | None = None
        self._cur_priority = -1
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._vol_err_logged = False

    # ---------------- mixer ----------------
    def _amixer(self, *args: str) -> subprocess.CompletedProcess:
        cmd = ["amixer", "-M"] + (["-c", self.card] if self.card is not None else []) + list(args)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5)

    def device_present(self) -> bool:
        """True bila kartu ada di /proc/asound/cards (selalu True untuk kartu default)."""
        if self.card is None:
            return True
        try:
            text = CARDS_FILE.read_text()
        except OSError:
            return True  # tidak bisa memastikan -> biar aplay yang melapor
        for line in text.splitlines():
            m = re.match(r"\s*(\d+)\s+\[(\S+)\s*\]", line)
            if m and self.card in (m.group(1), m.group(2)):
                return True
        return False

    def _control(self) -> str | None:
        if self.mixer_control:
            return self.mixer_control
        r = self._amixer("scontents")
        return pick_control(r.stdout) if r.returncode == 0 else None

    def apply_volume(self, pct: int | None = None) -> dict:
        """Setel volume (default: self.volume_pct). Return {ok, control, volume_pct, error}."""
        pct = self.volume_pct if pct is None else pct
        if pct is None:
            return {"ok": True, "control": None, "volume_pct": None, "error": None}
        pct = max(0, min(100, int(pct)))
        try:
            control = self._control()
            if not control:
                raise RuntimeError(f"kontrol volume tidak ditemukan di kartu {self.card or 'default'}")
            r = self._amixer("sset", control, f"{pct}%", "unmute")
            if r.returncode != 0:
                # sebagian kontrol tidak punya switch mute
                r = self._amixer("sset", control, f"{pct}%")
            if r.returncode != 0:
                raise RuntimeError((r.stderr or r.stdout).strip() or f"amixer exit {r.returncode}")
            self._vol_err_logged = False
            return {"ok": True, "control": control, "volume_pct": parse_volume(r.stdout), "error": None}
        except FileNotFoundError:
            err = "amixer tidak ditemukan (pasang alsa-utils)"
        except Exception as e:
            err = str(e)
        if not self._vol_err_logged:
            log.warning("gagal menyetel volume speaker: %s", err)
            self._vol_err_logged = True
        return {"ok": False, "control": None, "volume_pct": None, "error": err}

    def set_volume(self, pct: int) -> dict:
        self.volume_pct = pct
        return self.apply_volume()

    # ---------------- antrean ----------------
    def _enqueue(self, name: str, priority: int, waiter: dict | None = None) -> str | None:
        """Masukkan ke antrean; return pesan error atau None."""
        path = self.library.resolve(name) if self.library is not None else self.sounds_dir / name
        if path is None or not path.exists():
            return f"file suara tidak ada: {name} (cek pustaka suara / tools/make_sounds.py)"
        try:
            self._q.put_nowait((-priority, next(self._seq), str(path), priority, waiter))
        except queue.Full:
            return f"antrean speaker penuh, {name} dibuang"
        with self._lock:
            if self._proc and self._proc.poll() is None and priority > self._cur_priority:
                self._proc.terminate()  # sela suara yang lebih rendah
        return None

    @property
    def sounding(self) -> bool:
        return self._cur_priority >= 0

    def play(self, name: str, priority: int = 1) -> None:
        if not self.enabled:
            log.info("speaker nonaktif, lewati %s", name)
            return
        err = self._enqueue(name, priority)
        if err:
            log.warning(err)

    def self_test(self, sound: str = "test.wav", timeout: float = 20.0) -> dict:
        """Putar `sound` dan tunggu hasil aplay (blocking). Untuk tombol uji web dan diagnostik."""
        info = {"device": self.device, "card": self.card, "sound": sound}
        if not self.enabled:
            return {**info, "ok": False, "error": "speaker nonaktif (speaker.enabled: false)"}
        if not self.device_present():
            return {**info, "ok": False, "present": False,
                    "error": f"kartu suara '{self.card}' tidak terdeteksi (cek aplay -l dan deploy/check_i2s.sh)"}
        waiter = {"done": threading.Event()}
        err = self._enqueue(sound, 1, waiter)
        if err:
            return {**info, "ok": False, "present": True, "error": err}
        if not waiter["done"].wait(timeout):
            return {**info, "ok": False, "present": True, "error": "timeout menunggu pemutaran"}
        return {**info, "present": True, **waiter["result"]}

    def stop_playback(self) -> None:
        """Hentikan suara yang sedang diputar dan kosongkan antrean (thread speaker tetap jalan)."""
        try:
            while True:
                item = self._q.get_nowait()
                waiter = item[4]
                if waiter is not None:
                    waiter["result"] = {"ok": False, "error": "dihentikan", "volume": {}, "duration_s": 0}
                    waiter["done"].set()
        except queue.Empty:
            pass
        with self._lock:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()

    def stop(self) -> None:
        self._stop.set()
        self._q.put((-99, next(self._seq), "", 99, None))
        with self._lock:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()

    def _play_now(self, path: str, prio: int) -> dict:
        vol = self.apply_volume()
        t0 = time.monotonic()
        res = {"ok": False, "error": None, "returncode": None, "interrupted": False,
               "volume": vol, "ts": time.time()}
        data = with_preroll(path, self.preroll_ms)
        try:
            with self._lock:
                if data is None:
                    self._proc = subprocess.Popen(["aplay", "-q", "-D", self.device, path],
                                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                else:
                    self._proc = subprocess.Popen(["aplay", "-q", "-D", self.device, "-"], stdin=subprocess.PIPE,
                                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                self._cur_priority = prio
            if data is None:
                _, err = self._proc.communicate(timeout=60)
            else:
                try:
                    _, err = self._proc.communicate(input=data, timeout=60)
                except BrokenPipeError:  # aplay disela (terminate) saat masih menulis
                    self._proc.wait(timeout=5)
                    err = b""
            rc = self._proc.returncode
            res["returncode"] = rc
            res["interrupted"] = rc == -15
            res["ok"] = rc in (0, -15)
            if not res["ok"]:
                res["error"] = err.decode(errors="ignore").strip() or f"aplay exit {rc}"
                log.warning("aplay error: %s", res["error"])
        except subprocess.TimeoutExpired:
            self._proc.kill()
            res["error"] = "aplay timeout"
        except FileNotFoundError:
            log.error("aplay tidak ditemukan (sudo apt install alsa-utils)")
            res["error"] = "aplay tidak ditemukan"
            self.enabled = False
        except Exception as e:
            log.exception("gagal memutar %s", path)
            res["error"] = str(e)
        finally:
            self._cur_priority = -1
        res["duration_s"] = round(time.monotonic() - t0, 2)
        return res

    def _prime(self) -> None:
        """Kontrol volume softvol baru muncul setelah device pertama kali dibuka: putar hening sebentar,
        supaya suara pertama tidak memakai volume bawaan."""
        if not self.enabled or self.volume_pct is None or not self.device_present():
            return
        try:
            control = self._control()
            if control and self._amixer("sget", control).returncode == 0:
                return
            subprocess.run(["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", "48000", "-c", "2", "-D", self.device],
                           input=bytes(48000 // 10 * 4), capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as e:
            log.debug("persiapan kontrol volume gagal: %s", e)

    def run(self) -> None:
        self._prime()
        while not self._stop.is_set():
            _, _, path, prio, waiter = self._q.get()
            if self._stop.is_set() or not path:
                break
            res = self._play_now(path, prio)
            self.last = {"sound": Path(path).name, **res}
            if waiter is not None:
                waiter["result"] = res
                waiter["done"].set()
