# Progres pengerjaan Guardian

Terakhir diperbarui: 27-11-2026. Dokumen ini adalah titik lanjut kerja. Mulai sekarang pengembangan `sbc/`
dilakukan langsung di Orange Pi lewat SSH. Rencana lengkap ada di `../plan.md`, aturan kerja di `../CLAUDE.md`.

---

## 1. Ringkasan status

| Bagian | Status | Teruji di mana |
|---|---|---|
| `sbc/` program pocket device (M4–M7b) | Kode lengkap | Orange Pi (Arch Linux ARM): 16 unit test lulus. `python -m guardian` dengan kacamata asli **belum dicoba** |
| `kamera esp32s3/` firmware kacamata (M1–M2) | Kode lengkap, fw 2.0.0 | **Terverifikasi 27-11-2026**: stream MJPEG tampil di browser, MQTT `online`/`hr`/`status`/`camera/state` diterima di Orange Pi |
| Model senjata (M8) | **Tahap 1 disiapkan**: `model/train.ipynb` (Colab) + `model/README.md`. Belum ada dataset/training | – |
| Jaringan (M3) | **Berubah dari plan**, lihat bagian 2 | **Berjalan**: Wi-Fi `SAFE`, mDNS `guardian.local` ↔ `guardian-glasses.local`, broker `0.0.0.0:1883` |

### Hasil uji integrasi ESP ↔ Orange Pi (27-11-2026)
- OS Orange Pi ternyata **Arch Linux ARM** (setup: `deploy/setup_arch.sh`, bukan `setup_pi.sh`). mDNS lewat
  **systemd-resolved** (avahi tidak dipakai). Hostname diganti `teen-pc` → `guardian`.
- Sensor kamera terdeteksi **OV3660** (bukan OV2640). `camera/state` cocok dengan `camera.sensor` di config.yaml, `errors` kosong.
- Stream 15–28 fps QVGA (target M1 ≥ 10 fps terpenuhi). RSSI −44..−49 dBm, baterai kacamata ~3.96 V.
- Heart rate: tanpa jari `ir` ≈ 1 000, menempel `ir` ≈ 101 000–103 000 (di bawah jenuh 250 000), bpm 77–96 stabil
  setelah ±10 s. Saat jari baru ditempel `ir` sempat 50 014 (tepat di ambang 50 000) → `finger` bisa berkedip sesaat.

### Hasil model v3 (02-12-2026)
Kelas `[pisau, gunting]` (menyimpang dari K13 `senjata_tajam`; belum diterapkan ke `config.yaml`).
Script `model/local/train_v3.py` + `model/remote_train_v3.sh` (vast.ai). Data: gunting primer Roboflow v3 (train S003+S005)
+ pisau sekunder `knife-detection-3wp7q`. 150 epoch, YOLOv5n 320. Hasil di `model/local/work/hasil_v3/`.
- Val sesi yang dilatih (S003/S005, 15% frame terakhir): gunting mAP50 **0.62**.
- Test sesi tak terlihat (S001, S002, S004): gunting mAP50 **0.275**, pisau **0**. S004 per frame (conf 0.25):
  recall 0.31 @IoU0.5 tapi **0.55 @IoU0.3, presisi 0.86–0.92**. Kotak label lebih lebar dari prediksi (ikut tangan).
- Masalah: (1) generalisasi antar-sesi lemah (baru 2 sesi latih); (2) pisau sekunder (dapur, foto produk) tidak
  berpindah ke kamera kacamata, "pisau" S002 sebenarnya bilah panjang; (3) false positive `gunting` pada tangan
  yang memegang benda; (4) kotak label tidak konsisten (sebagian ikut tangan).
- **v4 disiapkan (04-12-2026, keputusan user: fokus gunting saja)**: `model/local/train_v4.py` +
  `model/remote_train_v4.sh`, kelas `[gunting]`. Primer = primary_v3 (split sama, kotak pisau dibuang), sekunder
  gunting d0/d4/d5/d6 (+dedup d6/d7), hard negative pisau/palu/pulpen/sendok/garpu/cutter/kunci pas (rasio 0.7).
  Train 1983 sekunder (1167 gunting + 816 negatif) + 1114 primer x2. Smoke test 1 epoch lulus; belum dilatih penuh.
- **v5 disiapkan (07-12-2026, menggantikan v4; keputusan user: gunting + pisau)**: dataset primer baru Roboflow
  "senjata tajam" v1 (`model/senjata tajam.v1-gunting-pisau.yolov5pytorch.zip`, 5649 gambar, sesi S003, S004, S006,
  S007, S008; semua frame tercocokkan ke sesi). `model/local/train_v5.py` + `model/remote_train_v5.sh`, kelas
  `[gunting, pisau]`. Test = sesi S004+S008 (gunting 858, pisau 42); pisau primer hampir semuanya di S007 (train).
  Train 3933 primer x1 + 4089 sekunder (gunting 1350, pisau 1861 kotak, 1166 negatif; gambar `cutter` dibuang).
  Smoke test 1 epoch lulus; belum dilatih penuh. Sesi S001/S002 tidak ada di dataset ini.
- **Hasil v5 (08-12-2026, vast.ai RTX 4060, 150 epoch, 1,2 jam)**: `model/local/work/hasil_v5/`,
  `yolov5n_gunting_pisau.onnx`. Val gabungan mAP50 0.737 (didominasi sekunder). Test mAP50: **gunting S004 0.695**
  (v3: 0.30), **gunting S008 0.289**, pisau ~0 (hanya 42 kotak). Val S007 (sesi latih) pisau hanya 0.34.
  Simulasi runtime (conf 0.45, 3/5 frame): frame bersenjata ter-alarm S004 63%, S008 10%; alarm palsu rendah.
  Masalah: (1) S008 redup + blur gerak + gunting tertutup tangan; (2) pisau tertukar dengan **HP di tangan** dan
  **lengan terjulur**; (3) objek S007 sangat kecil (median luas kotak 0.2–0.3% frame ≈ 15 px di 320) dan sulit di
  imgsz 320 (K1/K4). Langkah: data negatif HP/lengan, rekaman pisau jarak dekat, latih ulang semua sesi.
- **Auto-label (12-12-2026)**: `model/autolabel.py` membuat pre-label YOLOv5 dari model v5 (gabungan input 320+480,
  conf 0.30) untuk dikoreksi di Roboflow. Sesi baru **S009** (pisau + gunting, 1173 frame) sudah diproses ke
  `dataset_raw/autolabel/S009` (upload) dan `S009_cek` (laporan/preview): 752 kotak gunting, 148 pisau; 289 frame
  hanya punya deteksi lemah. Gunting dekat bagus; pisau sering terlewat atau tertukar jadi gunting. Model COCO
  (yolov5m) dicoba sebagai bantuan dan tidak mendeteksi apa pun, jadi dibuang.
- **v6 disiapkan (12-12-2026, keputusan user: pisau v5 tidak dipakai)**: `model/local/train_v6.py` (memakai fungsi
  `train_v5.py`) + `model/remote_train_v6.sh`. Primer = v5 hanya gunting (1909 gambar berpisau dibuang utuh) +
  `sajam.v1-v6.yolov5pytorch.zip` (S009 hasil koreksi: 935 gunting, 364 pisau). Test = S004 + S008 utuh + blok
  S009 70–80% (gunting 878, pisau 78 kotak); val = 15% akhir tiap sesi; jeda 5 frame di sekitar blok. Train 3197
  primer (gambar berpisau x3) + 4089 sekunder. Smoke test 1 epoch lulus.
- **Hasil v6 (12-12-2026, 150 epoch, 1,7 jam)**: `model/local/work/hasil_v6/`. Test (S004+S008+blok S009) mAP50:
  gunting 0.469, pisau 0.367 (78 kotak; v5 ~0). Val gabungan 0.772. ONNX `[1,6300,7]` disalin ke `sbc/models/`
  (perlu di-scp ke Orange Pi karena `*.onnx` tidak masuk git). Analisis per sesi belum dibuat.
- **Uji v6 di Orange Pi (12-12-2026)**: gunting cukup bagus, pisau sulit terdeteksi. CPU 76 °C, vision diperlambat
  (1,45 fps). Penyebab utama: pisau primer hanya 245 kotak dari 1 sesi. User merekam **S010** (pisau, 3329 frame).
- **Dataset `model/sajam.v3-manual-aurel.yolov5pytorch.zip` (16-12-2026)**: label manual S009 (1061 gambar: 876
  gunting, 345 pisau) + S010 (1898: 500 gunting, 1784 pisau). Format bersih (tanpa duplikat/kotak aneh). Dicek
  dengan model v6: ±140 frame kandidat label salah, terutama **pisau kedua yang tergeletak (lantai/kursi) tidak
  dilabel di S009** (blok frame 180–226, 433–443, 783–792, 900–929, 1199–1248, 1817–1848). Daftar:
  `dataset_raw/cek_label_sajam_v3.txt`. **Keputusan user: frame kandidat dibuang** (bukan diperbaiki) ->
  `model/sajam.v3-manual-aurel-bersih.yolov5pytorch.zip`: 2819 gambar (S009 938: 779 gunting, 302 pisau;
  S010 1881: 495 gunting, 1770 pisau). Langkah berikutnya: training v7 dari zip bersih ini.
- **v7 disiapkan (16-12-2026)**: `model/local/train_v7.py` (+ train_v6/v5) dan `model/remote_train_v7.sh`. Sumber:
  v5 (gunting saja, gambar berpisau dibuang) + sajam v3 bersih (S009, S010) + sekunder. Test = S004 + S008 + **S009
  utuh** (gunting 1637, pisau 302; sesi pisau yang tidak dilatih). Train primer 3926 gambar (gunting 1783, pisau
  1496; gambar berpisau x2). Val **hanya primer** (best.pt dipilih dari tampilan kamera). Mulai dari yolov5n.pt.
  Uji pengaruh data sekunder (pertanyaan user): script menjalankan run A `SEC_FRAC=1` dan B `SEC_FRAC=0` berurutan.
  Smoke test 1 epoch lulus. Setelah pemenang dipilih: run final `--test-sess ""`.
- **Temuan (16-12-2026): oversampling v3–v7 tidak pernah berjalan.** YOLOv5 membuang path ganda di daftar train
  (cache label berupa dict per path), jadi "x2/x3" hanya memakai tiap gambar sekali. Run A/B v7 yang sedang jalan
  juga begitu (tetap adil sebagai perbandingan). Diperbaiki di `train_v7.py`: pengulangan berupa salinan/hardlink
  bernama beda di `work/oversample_v7/` (terverifikasi: YOLOv5 memuat 9509 gambar, 1494 salinan berpisau).
  Server: versi dikunci `yolov5@33ae15e` + `ultralytics==8.4.220` (ultralytics baru mengubah `intersect_dicts`).
- **Hasil v7 A/B (16-12-2026)** (`model/local/work/hasil_v7/`). **A (dengan sekunder) menang** — data sekunder
  membantu, tidak merusak. Test S004+S008+S009 mAP50: A gunting 0.697 / pisau 0.242; B 0.603 / 0.235. Val primer:
  A 0.524, B 0.485. Simulasi runtime (conf 0.45, 3-dari-5, porsi frame ber-objek yang memicu alert):
  A S004 gunting 0.65, S008 0.27, S009 0.67, S009 pisau 0.13; B 0.77 / 0.16 / 0.54 / 0.06; alarm palsu ≤ 0.06
  (kecuali S004 yang hanya 12 frame kosong). Dibanding v6 di sesi yang sama-sama tidak dilatih: S004 0.56, S008 0.16.
  **Pisau tidak menggeneralisasi ke sesi baru**: recall pisau S009 0.14 (0.30 bahkan di conf 0.05), bukan karena
  ukuran (median 102 px vs 82 px di S010) atau tertukar dengan gunting, melainkan latar: S009 di kain hijau + pisau
  dapur besar, S010 di kardus/kayu. Pisau primer baru dari 1 sesi → perlu lebih banyak sesi pisau dengan latar beragam.
  S008 (redup/blur) tetap lemah di semua model.
- **Run final v7 disiapkan**: `train_v7.py --stage prepare --test-sess ""` → `v7_upload.zip` (train 5540 gambar,
  gunting 3145, pisau 1766; val 984; tanpa test). Server: `bash remote_train_v7final.sh 2>&1 | tee
  train_v7final.log` (pembungkus `remote_train_v7.sh` dengan SEC_FRACS=1 RES=hasil_v7final; menolak zip yang masih
  berisi test). Untuk mengulang A/B: prepare default.
- **Hasil run final v7 (17-12-2026)** (`model/local/work/hasil_v7final/`, log `train_v7final.log`): 150 epoch,
  best ep 147 (hampir plateau). Val primer (984 gambar, 15% akhir tiap sesi): mAP50 all 0.647, gunting 0.632, pisau
  0.663 (A: 0.524). Simulasi runtime di val vs A: pisau S010 alert 0.60 (A 0.27), gunting S004 0.89 (0.30), S008 0.65
  (0.00), S009 0.88 (0.86). Kelemahan: **alarm palsu gunting di S007** (46% frame tanpa gunting; benda gelap di tangan
  dekat wajah, kemungkinan ponsel/gelas, frame 2669–2680, conf 0.46–0.81); pisau kecil di lantai/kursi hitam S009
  masih terlewat. Dipasang: `sbc/models/yolov5n_gunting_pisau_v7.onnx`, `config.yaml` → v7.
  Server vast LA (DMIT) tak terjangkau langsung dari ISP user: upload via `gdown`, unduh via SSH proxy `ssh2.vast.ai`.

### Milestone (plan.md bagian 11)
| # | Status |
|---|---|
| M0 Setup Orange Pi, SSH, Tailscale, venv, Mosquitto | **Sebagian**: SSH, venv, Mosquitto, hostname `guardian` selesai. Sisa: Tailscale, `.env` |
| M1 Firmware kamera MJPEG | **Selesai** (15–28 fps QVGA) |
| M2 Firmware MAX30102 + MQTT + LWT + tuning | **Sebagian**: hr/status/online/camera/state jalan. Sisa: uji `camera/set` (+ error), LWT saat daya dicabut |
| M3 Jaringan | Diganti: Wi-Fi modem + mDNS (bagian 2) |
| M4 Ingest + LED + simulator | Kode jadi; perlu verifikasi pin dan hardware |
| M5 Preprocess + YOLOv5n + benchmark | Kode jadi; perlu `yolov5n.onnx` COCO + `bench_detector.py` |
| M6 Event engine + Telegram + speaker + LED | Kode jadi; perlu `.env` Telegram dan uji tiap event |
| M7 Web + PWA | Kode jadi; uji via Tailscale HTTPS |
| M7b Rekam dataset | Kode jadi (tervalidasi di smoke test laptop) |
| M8 Model terlatih | **Sebagian**: v7 `yolov5n_gunting_pisau_v7.onnx` (17-12-2026) dipasang di `config.yaml` untuk uji di Orange Pi (lihat "Hasil model v3" dst.) |
| M9 Integrasi + systemd + uji lapangan | Belum |

---

## 2. Keputusan yang menyimpang dari plan.md

| Topik | plan.md | Sekarang | Alasan |
|---|---|---|---|
| Jaringan lokal | Orange Pi jadi AP `guardian-ap`, subnet `192.168.50.0/24`, IP statis | **Wi-Fi bawaan modem USB 4G** (SSID `SAFE`). Orange Pi, kacamata, dan HP semua jadi klien modem. IP dari DHCP modem | Modem sudah memancarkan Wi-Fi; `wlan0` Orange Pi bebas |
| Penemuan alamat | IP statis | **mDNS**: Orange Pi = `guardian.local`, kacamata = `guardian-glasses.local` | IP DHCP berubah-ubah |
| Mosquitto | listener `127.0.0.1` + `192.168.50.1` | `listener 1883 0.0.0.0` (`sbc/deploy/mosquitto-guardian.conf`) | IP Orange Pi tidak tetap. Konsekuensi: broker tanpa password terbuka di Wi-Fi modem dan Tailscale |
| Pin baterai kacamata | A0 / GPIO1 | **GPIO4 (D3)**, divider 2×100k | Mengikuti wiring lama |
| Bagian 3 plan.md (`nmcli hotspot`) | Dipakai | **Tidak dipakai**; plan.md belum diperbarui | – |

### Keputusan terbuka yang sudah dijawab user
- K1: YOLOv5n 320.
- K2: ONNX Runtime default, NCNN opsional (`vision.backend`). Putuskan final setelah benchmark M5.
- K13 (27-11-2026): satu kelas `senjata_tajam`. **Diganti 12-12-2026** (user melatih v5/v6 dua kelas dan meminta
  model dipasang): kelas `[gunting, pisau]`; `config.yaml` `vision.model/names/classes` sudah diset untuk model v6.
- K14 (sebagian, 27-11-2026): **tahap 1 data publik** (Roboflow + negatif COCO) di **Google Colab**, data primer
  kacamata menyusul untuk fine-tune tahap 2. Target jumlah/jadwal 9A.5 dan 9A.11 belum ditetapkan.
- K10: baterai pocket device **Li-ion 1S** (`power.cells: 1`), kurva 4.20=100, 3.85=60, 3.70=30, 3.50=10, 3.30=0.

### Keputusan yang masih terbuka (tanyakan user sebelum memutuskan)
K3 pin UART/GPIO/I2C Orange Pi, K4 resolusi QVGA vs VGA, K5 ambang HR (sementara 120/45 bpm, sustain 10 s),
K6 klip video, K7 isi suara (sementara beep placeholder dari `tools/make_sounds.py`), K8 retensi (sementara 7 hari),
K9 rangkaian LED (sementara tabel 7.1b apa adanya), K11 posisi INA219, K12 preset kamera (hanya `default`),
K14 target jumlah data dan jadwal pengambilan data primer.

---

## 3. Isi repo (https://github.com/Abedtegar/Pocket)

```
plan.md                 rencana lengkap
CLAUDE.md               aturan kerja untuk Claude Code
docs/PROGRESS.md        dokumen ini
sbc/                    program pocket device (Python) -> DIKERJAKAN DI ORANGE PI
  guardian/             paket utama (python -m guardian)
  web/                  website + PWA
  tools/                fake_glasses, fake_gps, bench_detector, record_session, make_sounds, make_icons, hash_password
  deploy/               setup_pi.sh, mosquitto-guardian.conf, guardian-shutdown.sudoers
  systemd/              guardian.service
  tests/                pytest (tanpa hardware)
kamera esp32s3/         firmware kacamata (PlatformIO) -> TETAP DIKERJAKAN DI LAPTOP (butuh USB ke board)
```

Berkas yang **tidak ada di git** dan harus dibuat manual:
- `sbc/.env`: `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`, `WEB_PASSWORD_HASH` (dari `tools/hash_password.py`), `SESSION_SECRET`. Template: `sbc/.env.example`.
- `kamera esp32s3/include/secrets.h`: hanya di laptop. Template: `secrets.example.h`.
- `sbc/models/*.onnx`, `sbc/sounds/*.wav`, `sbc/web/icons/*.png` (dibuat oleh `setup_pi.sh`), `sbc/data/`, `sbc/dataset_raw/`.

---

## 4. Langkah berikutnya (urutan disarankan, di Orange Pi)

### 4.1 Verifikasi kamera tanpa Orange Pi (laptop, bisa kapan saja)
Laptop tersambung ke Wi-Fi `SAFE`, buka `http://guardian-glasses.local:81/stream`, atau IP dari baris serial
`[wifi] stream: http://...`. Pesan `[mqtt] gagal connect` di serial normal selama broker belum ada.
Sebelumnya stream timeout karena `STATIC_IP 192.168.50.10` tidak cocok dengan subnet modem. Sekarang sudah DHCP
(`STATIC_IP ""`), perlu **upload ulang** firmware terbaru (dengan mDNS).

### 4.2 Setup Orange Pi (M0) — sudah dijalankan; OS ternyata Arch, pakai `deploy/setup_arch.sh`
```bash
git clone https://github.com/Abedtegar/Pocket.git ~/guardian    # path dipakai systemd/guardian.service
cd ~/guardian/sbc
bash deploy/setup_pi.sh        # apt (mosquitto, avahi, libnss-mdns, ...), hostname -> guardian, venv, suara, ikon, sudoers, unit systemd
.venv/bin/python tools/hash_password.py   # salin hasil ke .env
nano .env
.venv/bin/pytest -q            # harus 16 passed
```
Cek: `ping guardian-glasses.local` dari Orange Pi, dan `mosquitto_sub -v -t 'glasses/#'` harus menerima `glasses/hr` tiap detik.
Kalau `.local` tidak terselesaikan (modem memblokir multicast), pakai IP: `MQTT_HOST` di secrets.h dan `glasses.stream_url` di config.yaml.

Tailscale (akses jarak jauh + HTTPS untuk PWA):
```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale serve --bg 8000
```

### 4.3 Verifikasi hardware dan isi nilai `# VERIFIKASI` di `sbc/config.yaml` (K3, tanyakan user)
| Item | Cara cek |
|---|---|
| `gps.port` | aktifkan overlay UART, `ls /dev/ttyS*`, `cat /dev/ttyS5` |
| `panic.gpio_chip`, `panic.line` | `gpioinfo`, pinout resmi Zero 2W |
| `status_led.lines` (r/g/b berbeda) | `gpioinfo` |
| `power.i2c_bus` | aktifkan overlay I2C, `i2cdetect -y <bus>` → `40` |
| `speaker.device` | `aplay -l` → `plughw:<card>,0` |
Modul yang belum terpasang: set `enabled: false`.

### 4.4 Model untuk uji pipeline (M5)
Ekspor `yolov5n.pt` COCO → ONNX 320 di PC/Colab (`sbc/models/README.md`), salin ke `sbc/models/yolov5n.onnx`,
set `vision.model` dan `classes: [knife]`, lalu `.venv/bin/python tools/bench_detector.py --model models/yolov5n.onnx`.
Catat FPS dan latensi per tahap, lalu putuskan K2 dan K4 bersama user.

### 4.5 Jalankan dan uji event (M6–M7)
`.venv/bin/python -m guardian`, buka `http://guardian.local:8000`. Cara memicu tiap event ada di `sbc/README.md` §4.
Setelah stabil: `sudo systemctl enable --now guardian`.

---

## 5. Catatan penting / jebakan yang sudah diketahui

- **Keamanan**: firmware lama (`config.h`) menyimpan API key OpenRouter `sk-or-v1-…`. File itu sudah dihapus dan
  tidak pernah masuk git, tapi key harus di-**rotate** di dashboard OpenRouter.
- ESP hanya melayani **satu klien stream**: koneksi baru menggantikan yang lama. Jangan buka stream ESP di browser
  saat `guardian` berjalan; tonton lewat web SBC (`/api/stream`).
  (11-12-2026) Sebelumnya loop stream berjalan di task httpd, jadi selama ada klien, ESP tidak menjawab request
  lain (browser timeout, Orange Pi tidak bisa menyambung → `no_frame`). Sekarang stream dijalankan di task sendiri
  (`httpd_req_async_handler_begin`), jadi "koneksi baru menggantikan yang lama" benar-benar jalan.
- (11-12-2026) **Kamera rusak setelah short + ganti konektor FPC**: OV3660 terdeteksi via I2C, tapi 0 frame.
  Firmware diagnostik `pio run -e camdiag -t upload` (src/diag/camdiag.cpp) menunjukkan semua sinyal DVP aktif
  kecuali **D6/Y8 (GPIO11) diam LOW** → tak ada penanda JPEG 0xFF → `fb_get` selalu gagal. Perbaiki solder pin Y8
  di konektor FPC (umumnya pin 14, bersebelahan DGND pin 15), lalu ulang camdiag sebelum upload firmware utama.
  Dilokalisasi: tanpa kamera GPIO11 tetap LOW walau pull-up; tanpa expansion board GPIO11 normal → **short
  GPIO11 ke GND ada di expansion board** (modul XIAO/ESP32-S3 sehat). Jembatan solder pin 14–15 FPC dibersihkan
  → **kamera normal lagi**: camdiag 10/10 frame; firmware utama VGA 640x480, `/capture` ~20 ms, stream 26,8 fps.
  `platformio.ini` kini punya `default_envs` supaya tombol Upload tidak ikut meng-upload camdiag/pinfind.
- (11-12-2026) **Keputusan user: hemat daya tanpa WiFi** (tanpa pembagi tegangan VBUS tambahan): WiFi tidak
  tersambung 60 s → kamera/HR standby + deep sleep, bangun tiap 1 menit memindai SSID (`src/power_save.cpp`,
  `SLEEP_*` di config.h). Berlaku juga saat tidak dicas. ESP tidak bisa membedakan sedang dicas atau tidak.
  Bug versi pertama: `gpio_deep_sleep_hold_en()` mengunci SEMUA pad (XCLK/SCCB kamera) dan bertahan melewati
  reset/upload → kamera tak terbaca setelah bangun. Diperbaiki: hanya LED yang di-hold, `releaseHolds()` di awal
  boot (juga di camdiag), dan bit power-down sensor dibersihkan setelah `esp_camera_init`.
- Ganti `framesize` memutus stream ESP sebentar; `stream_reader` menyambung ulang otomatis.
- PubSubClient (ESP) hanya publish QoS0; `online`/`camera/state` tetap retained, LWT QoS1, keepalive 10 s.
- Kontrak MQTT ESP ↔ SBC: boolean dikirim `0/1`, `framesize` berupa nama (`"QVGA"`). Didokumentasikan di
  `kamera esp32s3/README.md`. Jaga tetap cocok dengan `sbc/guardian/sensors/mqtt_client.py` dan `vision/camera_presets.py`.
- `power.fake_voltage` (uji baterai tanpa INA219) membuat shutdown hanya **dry-run**.
- Jika `WEB_PASSWORD_HASH` kosong, web **tanpa login**. Isi sebelum dipakai di lapangan.
- `hw_gpio.py` mendukung libgpiod Python v2 (`pip install gpiod`) dan v1 (`python3-libgpiod`). Kode hardware
  (gpiod, INA219, GPS UART, aplay) belum pernah dijalankan di perangkat asli, jadi bug di sana paling mungkin muncul.
- Diagnostik clang di VS Code untuk firmware ("Arduino.h not found") bukan error build; yang menentukan `pio run`.
