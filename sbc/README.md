# GUIDEO — program vest (Orange Pi Zero 2W)

Kamera USB, band BLE, GPS, tombol panic, dan INA219 → deteksi YOLOv5n dan aturan → speaker, Telegram, notifikasi HP,
dan dashboard. Kontrak data dan urutan uji hardware: `../docs/SMART_VEST.md`.

## 1. Instalasi di Orange Pi
Dari awal sampai HP menerima alarm: **[../docs/PASANG.md](../docs/PASANG.md)**. Ringkasnya:
```bash
cd ~/guardian/sbc
bash deploy/setup_arch.sh          # tanpa sudo. Arch (dipakai sekarang); Debian: deploy/setup_pi.sh
.venv/bin/python tools/hash_password.py   # salin hasilnya ke .env
nano .env                          # TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, WEB_PASSWORD_HASH
```
Lalu **verifikasi** nilai bertanda `VERIFIKASI` di `config.yaml`:

| Item | Cara cek |
|---|---|
| `gps.port` | aktifkan overlay UART (`orangepi-config`/`/boot/orangepiEnv.txt`), `ls /dev/ttyS*`, `cat /dev/ttyS5` |
| `panic.gpio_chip`, `panic.line` | `gpioinfo`, pinout resmi Zero 2W |
| `camera.port` | colok XIAO, `ls -l /dev/guardian-cam` |
| band | tidak perlu diisi: pasangkan dari aplikasi, menu Perangkat (cadangan: `tools/pair_band.py` lalu isi `band.address`) |
| `power.i2c_bus` | aktifkan overlay I2C, `ls /dev/i2c-*`, `i2cdetect -y <bus>` harus menemukan `40` |
| `speaker.card` | `bash deploy/check_i2s.sh`, lalu `bash deploy/setup_audio.sh NAMA_KARTU` |

Perangkat yang belum terpasang: set `enabled: false` di bagiannya (band, gps, panic, power, speaker, vision).

## 2. Model
Lihat `models/README.md`. Tanpa model, sistem tetap jalan (stream + preprocess tampil), detektor nonaktif.

## 3. Menjalankan
```bash
.venv/bin/pytest -q                       # unit test
.venv/bin/python -m guardian              # manual (Ctrl+C untuk berhenti)
sudo systemctl enable --now guardian      # sebagai service
journalctl -u guardian -f
```
Hotspot lokal: `bash deploy/setup_ap.sh`. Web: `http://192.168.60.1:8000` (hotspot) atau, setelah `bash deploy/setup_https.sh`, `https://<host>.<tailnet>.ts.net` (sama dengan alamat dari internet) setelah `sudo tailscale serve --bg 8000`
(PWA hanya bisa di-install lewat HTTPS Tailscale). Dokumentasi API: `/api/docs`.

## 4. Uji tanpa hardware
```bash
# terminal 1: kamera USB + band palsu; ketik h = HR tinggi, c = kamera mati, b = band mati
.venv/bin/python tools/fake_vest.py --video contoh.mp4
# terminal 2: GPS palsu (lintasan melingkar), ketik x = fix hilang
.venv/bin/python tools/fake_gps.py --lat -7.28 --lon 112.79
# config.yaml: camera.port: /tmp/fake_cam ; band.address: "tcp:127.0.0.1:8092" ; gps.port: /tmp/fake_gps
# terminal 3
.venv/bin/python -m guardian
```

| Event | Cara memicu |
|---|---|
| `panic` | tombol fisik, atau tab Pengaturan → Simulasikan event |
| `weapon` | model COCO + `classes: [knife]`, tunjukkan pisau / video berisi pisau |
| `hr_high` / `hr_low` | ketik `h` / `l` di fake_vest (tunggu `sustain_s`) |
| `camera_offline` / `band_offline` | ketik `c` / `b` di fake_vest |
| `scream` / `distress` | `fake_vest.py --audio teriakan.wav`, ketik `m`; `distress`: ketik `h` juga |
| `help_call` | butuh `model/suara/tolong.onnx` ([cara membuatnya](../model/suara/README.md)) |
| `zone_enter` | buat zona di tab Zona yang memotong lintasan fake_gps |
| `gps_lost` | ketik `x` di fake_gps |
| `battery_low/critical` + shutdown | `PUT /api/settings {"power":{"fake_voltage":3.45}}` (shutdown jadi dry-run selama fake_voltage aktif) |
| outbox Telegram | cabut modem → picu event → pasang lagi → terkirim dalam ±30 s |

Data mentah semua sensor: `/api/debug/sensors` (Pengaturan → Diagnostik).

## 5. Rekam dataset (9A.7)
Tab **Kamera → Rekam dataset**. Hasil: `dataset_raw/S###_<tanggal>_<nama>/frames/*.jpg` + `meta.json`,
dan satu baris di `dataset_raw/dataset_log.csv`. Tanpa service: `tools/record_session.py` (hentikan service dulu,
karena port USB kamera hanya bisa dipakai satu program).

## 6. Catatan
- Parameter sensor dikirim ke XIAO sebagai JSON: bool → `0/1`, `framesize` → nama (`"QVGA"`); firmware membalas
  seluruh parameter aktif.
- Bila PulseAudio lama masih berjalan, matikan supaya tidak merebut kartu suara:
  `systemctl --user disable --now pulseaudio.socket pulseaudio.service`.
- Baterai: Li-ion 1S (`power.cells: 1`), kurva di `power.curve`. Isi `capacity_mah` untuk estimasi sisa waktu.
