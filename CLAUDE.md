# CLAUDE.md — Guardian pocket device

Rencana lengkap: `plan.md`. Isi folder:
- `sbc/` — program **pocket device** (Orange Pi Zero 2W, Python).
- `kamera esp32s3/` — **firmware kacamata** (PlatformIO, XIAO ESP32S3 Sense): hanya MJPEG `:81/stream` + MQTT
  (hr, status, LWT, camera/set/state, cmd). Build: `pio run`. Kontrak MQTT di `kamera esp32s3/README.md` harus
  tetap cocok dengan `sbc/guardian/sensors/mqtt_client.py` dan `sbc/guardian/vision/camera_presets.py`.

**Branch `smart-vest`: baca `docs/SMART_VEST.md` dulu** (kacamata diganti vest + band; kontrak USB/BLE menggantikan MQTT
secara bertahap). Bila bertentangan dengan dokumen lain, `SMART_VEST.md` yang berlaku.

**Baca `docs/PROGRESS.md` dulu**: status terkini, keputusan yang menyimpang dari plan, dan langkah berikutnya.
Pengembangan `sbc/` kini dilakukan langsung di Orange Pi (SSH). Firmware tetap di-build/upload dari laptop.
Perbarui `docs/PROGRESS.md` setiap kali milestone maju atau keputusan baru diambil.

## Jaringan (menyimpang dari plan.md bagian 3)
Semua perangkat jadi klien Wi-Fi modem USB 4G (bukan AP Orange Pi). Alamat lewat mDNS: Orange Pi `guardian.local`
(hostname `guardian`, avahi), kacamata `guardian-glasses.local`. Mosquitto listen `0.0.0.0:1883`.

## Aturan
- Kerjakan per milestone (plan.md bagian 11). Keputusan di bagian 12 (K2–K14) **tanyakan ke user** dulu.
- Target runtime: Orange Pi OS (Linux, Python ≥ 3.10). Kode hardware (gpiod, smbus2, serial, aplay) hanya jalan di sana;
  tiap modul hardware punya `enabled` di `config.yaml`.
- Rahasia hanya di `sbc/.env` (gitignored). Nilai pin/bus bertanda `# VERIFIKASI` di `config.yaml` belum final (K3).
- Satu proses asyncio (`python -m guardian`); komponen blocking di thread, kirim ke loop via `Bus.publish_threadsafe`
  atau `loop.call_soon_threadsafe`. Vision selalu memproses frame terbaru.
- Event baru: tambah ke `SEVERITY`/`SOUNDS` di `guardian/engine/event_engine.py`, `TITLES` di `outputs/telegram.py`,
  `TYPE_LABEL` di `web/app.js`, cooldown di `config.yaml`, dan `EVENT_LABELS` di `automation/blocks.py`
  (template default dicek setara dengan aksi default oleh `tests/test_automation.py`).
  Notifikasi HP ikut otomatis (judul dari `TITLES`) bila severity ≥ 2, sama dengan pop-up alarm.

## Peta kode (`sbc/guardian/`)
- `__main__.py` merakit semua komponen; `context.py` wadah komponen untuk API.
- `ingest/stream_reader.py` MJPEG ESP → frame terbaru. `vision/` preprocess (lapis 2), detector (ONNX/NCNN), temporal, pipeline, camera_presets (lapis 1 + preset).
- `sensors/` MQTT, GPS, panic button, INA219 power, netcheck. `hw_gpio.py` abstraksi libgpiod v1/v2.
- `engine/` rules (HR sustain, baterai, offline, GPS), zones, event_engine (cooldown, simpan, dispatch).
- `outputs/` telegram (+outbox), speaker (aplay prioritas), bt_audio (HW-BT), sound_library (WAV bawaan +
  kustom `data/sounds/`, konversi ffmpeg + penguatan ke `sound_target_lufs`), talk (bicara langsung: WebSocket
  `/ws/talk` PCM16 → stdin `aplay`; web `talk.js` + `talk-worklet.js`), status_led (pola 7.1b + `led_override`).
  webpush (notifikasi HP/VAPID: tiap event pop-up alarm, ambang `POPUP_MIN_SEVERITY` = `onEvent` di `web/app.js`;
  kunci `data/vapid_private.pem`, langganan tabel `push_subs`, handler push di `web/sw.js`).
- `automation/` aturan kustom Blockly: `blocks.py` (katalog, template default, validasi), `runner.py` (interpreter).
  Aktif → `EventEngine.emit()` memanggil `automation.on_event` alih-alih `_default_actions`. Web: `web/automation.js`
  (definisi blok; nama tipe/field HARUS sama dengan `blocks.py`).
- `web/` dashboard **GUIDEO** (GSM acuan: `docs/guideo-prototype.html`). JS hanya bergantung pada `id`/`data-*`; bagian tanpa desain
  resmi ditandai `DESAIN SEMENTARA`. Ubah aset → naikkan `?v=` di `index.html` + `sw.js` (dicek `tests/test_web.py`).
  `web/lama/` = dashboard lama (`/lama/`), dihapus setelah GUIDEO teruji di HP; jangan dikembangkan.
- `storage/` SQLite (skema 6.5) + snapshot. `recorder.py` mode rekam dataset. `api/` FastAPI + WS.

## Perintah
```bash
cd sbc && .venv/bin/pytest -q              # unit test (tanpa hardware)
.venv/bin/python -m guardian               # jalankan
.venv/bin/python tools/fake_glasses.py     # simulator kacamata (MJPEG :8081 + MQTT)
.venv/bin/python tools/fake_gps.py         # simulator GPS (/tmp/fake_gps)
.venv/bin/python tools/bench_detector.py --model models/yolov5n.onnx
.venv/bin/python tools/check_speaker.py      # uji speaker + volume tanpa guardian
```
