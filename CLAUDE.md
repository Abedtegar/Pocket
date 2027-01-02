# CLAUDE.md — GUIDEO smart vest

Isi folder:
- `sbc/` — program **vest** (Orange Pi Zero 2W, Python).
- `kamera esp32s3/` — **firmware kamera** (PlatformIO, XIAO ESP32S3 Sense): JPEG + status lewat USB serial.
- `band esp32c3/` — **firmware band** detak jantung (ESP32-C3 + MAX30102): BLE.
- `android/` — **aplikasi HP** (Kotlin): dashboard + pemilih jalur + alarm latar belakang. Baca `android/README.md`.

**Baca `docs/SMART_VEST.md` dulu**: keputusan, kontrak data, status tiap langkah. Bila bertentangan dengan `plan.md` atau
dokumen lain, `SMART_VEST.md` yang berlaku. Kontrak ada di dua sisi dan harus diubah bersama:
`kamera esp32s3/include/packet.h` ↔ `sbc/guardian/ingest/usb_protocol.py`, dan
`SPECS` di `kamera esp32s3/src/camera_tuning.cpp` ↔ `vision/camera_presets.py` (dicek `test_firmware_packet.py`), dan
`band esp32c3/src/main.cpp` ↔ `sbc/guardian/sensors/band.py`, dan
`/ws/alarm` di `sbc/guardian/api/ws.py` ↔ `android/core/.../AlarmClient.kt`, dan
`/api/child/*` di `api/child.py` + `COMPANY`/`MAGIC` di `sensors/beacon.py` ↔ `android/core/.../ChildClient.kt`, dan
`/ws/child/call` di `api/call.py` ↔ `PanicLine.kt`, `TYPES` di `emergency.py` ↔ `Alarm.isCall`, dan
`/ws/assist` di `api/assist.py` + `for_phone` di `vision/assist.py` ↔ `AssistClient.kt` (`AssistSettings`), `vision/detector.py` ↔ `Yolo.kt` (dicek `YoloTest`), dan
`App.send` di `web/app.js` ↔ `MainActivity.command`.
`model/perkelahian/KONTRAK.md` ↔ `sbc/guardian/fight/`, `/api/fight` di `web/devices.js`, dan rekaman `tools/record_fight.py`.
`audio/mel.py` adalah masukan model di `model/suara/`: mengubahnya berarti model dibuat ulang.

Sistem lama (kacamata, MQTT, LED, speaker Bluetooth) ada di branch `final`. **Jangan mengubah `final`.**

Memasang dari awal: `docs/PASANG.md`. **Baca `docs/PROGRESS.md` dulu**: status terkini, keputusan yang menyimpang dari plan, dan langkah berikutnya.
Pengembangan `sbc/` kini dilakukan langsung di Orange Pi (SSH). Firmware tetap di-build/upload dari laptop.
Perbarui `docs/PROGRESS.md` setiap kali milestone maju atau keputusan baru diambil.

## Jaringan
Tenda U11 menjadi hotspot 5 GHz `GUIDEO` (`192.168.60.1`, `deploy/setup_ap.sh`) dan meneruskan internet modem 4G USB.
Alamat Tailscale yang sama dibuka langsung di hotspot lewat HTTPS (`deploy/setup_https.sh`, `api/tls.py`).
Kamera memakai USB dan band memakai BLE, jadi keduanya tidak butuh jaringan.

## Aturan
- Kerjakan per milestone (plan.md bagian 11). Keputusan di bagian 12 (K2–K14) **tanyakan ke user** dulu.
- Target runtime: Orange Pi OS (Linux, Python ≥ 3.10). Kode hardware (gpiod, smbus2, serial, bleak, aplay) hanya jalan di sana;
  tiap modul hardware punya `enabled` di `config.yaml`.
- Rahasia hanya di `sbc/.env` (gitignored). Nilai pin/bus bertanda `# VERIFIKASI` di `config.yaml` belum final (K3).
- Satu proses asyncio (`python -m guardian`) + satu proses vision (`vision/worker.py`; jangan impor cv2/onnxruntime di proses
  utama, dicek `tests/test_worker.py`); komponen blocking di thread, kirim ke loop via `Bus.publish_threadsafe`
  atau `loop.call_soon_threadsafe`. Vision selalu memproses frame terbaru.
- Event baru: tambah ke `SEVERITY`/`SOUNDS` di `guardian/engine/event_engine.py`, `TITLES` di `outputs/telegram.py`,
  `TYPE_LABEL` di `web/app.js`, cooldown di `config.yaml`, dan `EVENT_LABELS` di `automation/blocks.py`
  (template default dicek setara dengan aksi default oleh `tests/test_automation.py`).
  Notifikasi HP ikut otomatis (judul dari `TITLES`) bila severity ≥ 2, sama dengan pop-up alarm.

- Aplikasi Android bergantung pada `#talk-btn` (kelas `live`/`wait`), `#topbar.is-sub #nav-back`, cookie `guardian_session`,
  `#listen-btn`, dan `/api/auth`. Mengubahnya berarti mengubah `android/` juga. Repo publik: kunci tanda tangan hanya di GitHub Secrets.

## Peta kode (`sbc/guardian/`)
- `__main__.py` merakit semua komponen; `context.py` wadah komponen untuk API.
- `ingest/` kamera USB: `usb_protocol.py` (paket), `usb_camera.py` (frame terbaru, parameter sensor). `vision/` preprocess (lapis 2), detector (ONNX/NCNN),
  processor (satu frame), worker (proses terpisah), temporal, pipeline (tempo: fps adaptif + rem termal), camera_presets (lapis 1 + preset).
- `sensors/` band BLE, GPS, panic button, INA219 power, netcheck. `hw_gpio.py` abstraksi libgpiod v1/v2.
- `audio/` mikrofon XIAO: `mic.py` (penyangga RAM), `listen.py` (`/ws/listen`), `clips.py` (rekaman alarm `data/audio/`), `detector.py`
  + `worker.py` (proses terpisah; jangan diimpor di proses utama), `monitor.py` (event `scream`/`help_call`/`distress`).
- `fight/` deteksi perkelahian (bawaan mati): `detector.py` + `worker.py` (proses terpisah; jangan diimpor di proses utama), `logic.py` (aturan murni, dipakai juga
  `model/perkelahian/evaluasi.py`), `monitor.py` (event `fight`/`distress` + klip MP4 `data/clips/`).
- `location.py` memilih lokasi: HP anak (`gps_phone`) selama dekat vest, selain itu GPS vest (`gps_vest`) → state `gps`.
  `child.py` token dan bukti dekat HP anak; `sensors/beacon.py` memancarkan kode BLE acak.
- `api/guard.py` batas percobaan login dan ukuran kiriman. Kejadian diurutkan dengan `seq` (rowid), bukan jam: jam vest bisa mundur.
- `devices.py` login per HP (pengelola/pemantau, undangan, cabut); `api/devices.py`. Rute yang mengubah data hanya untuk pengelola.
- `emergency.py` panggilan darurat (toggle, suara dua arah, rekaman, berdering lagi = `ring` naik, sebab selesai = `why`) + `api/call.py`. Vest diam saat darurat; sirene di HP.
- `vision/assist.py` YOLO dibantu HP di hotspot (satu HP dipakai: pilihan pengelola → HP anak → urutan) + `api/assist.py` (pengaturan per HP). `sensors/band.py` `BandClient` juga mencari/memasangkan band (`api/band.py`).
- `engine/` rules (HR sustain, baterai, offline, GPS, `faults()` = bagian yang rusak), zones, event_engine (cooldown, simpan, dispatch).
- `outputs/` telegram (+outbox), speaker (aplay prioritas), sound_library (WAV bawaan +
  kustom `data/sounds/`, konversi ffmpeg + penguatan ke `sound_target_lufs`), talk (bicara langsung: WebSocket
  `/ws/talk` PCM16 → stdin `aplay`; web `talk.js` + `talk-worklet.js`).
  webpush (notifikasi HP/VAPID: tiap event pop-up alarm, ambang `POPUP_MIN_SEVERITY` = `onEvent` di `web/app.js`;
  kunci `data/vapid_private.pem`, langganan tabel `push_subs`, handler push di `web/sw.js`).
- `automation/` aturan kustom Blockly: `blocks.py` (katalog, template default, validasi), `runner.py` (interpreter).
  Aktif → `EventEngine.emit()` memanggil `automation.on_event` alih-alih `_default_actions`. Web: `web/automation.js`
  (definisi blok; nama tipe/field HARUS sama dengan `blocks.py`).
- `web/voice.js` suara µ-law, `web/call.js` kartu panggilan darurat, `web/devices.js` menu Perangkat. Dashboard disalin ke dalam APK saat
  build; naikkan `guideo-web` di `index.html` setiap kali aset berubah supaya APK memilih versi yang lebih baru.
- `web/vendor/` pustaka pihak ketiga (versi baru = folder baru, di-cache selamanya).
- `web/` dashboard **GUIDEO** (GSM acuan: `docs/guideo-prototype.html`). JS hanya bergantung pada `id`/`data-*`; bagian tanpa desain
  resmi ditandai `DESAIN SEMENTARA`. Ubah aset → naikkan `?v=` di `index.html` + `sw.js` (dicek `tests/test_web.py`).
  `web/lama/` = dashboard lama (`/lama/`), dihapus setelah GUIDEO teruji di HP; jangan dikembangkan.
- `storage/` SQLite (skema 6.5) + snapshot. `recorder.py` mode rekam dataset. `api/` FastAPI + WS.

## Perintah
```bash
cd sbc && .venv/bin/pytest -q              # unit test (tanpa hardware)
.venv/bin/python -m guardian               # jalankan
.venv/bin/python tools/fake_vest.py        # simulator kamera USB + band (set camera.port dan band.address)
.venv/bin/python tools/pair_band.py        # pairing band BLE tanpa aplikasi (cadangan)
.venv/bin/python tools/fake_gps.py         # simulator GPS (/tmp/fake_gps)
.venv/bin/python tools/bench_detector.py --model models/yolov5n.onnx
.venv/bin/python tools/check_speaker.py      # uji speaker + volume tanpa guardian
.venv/bin/python tools/record_voice.py --orang NAMA   # contoh suara "tolong" (rekaman jangan masuk git)
```
