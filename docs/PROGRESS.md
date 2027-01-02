# Progres pengerjaan Guardian

Terakhir diperbarui: 02-01-2027. Dokumen ini adalah titik lanjut kerja. Mulai sekarang pengembangan `sbc/`
dilakukan langsung di Orange Pi lewat SSH. Rencana lengkap ada di `../plan.md`, aturan kerja di `../CLAUDE.md`.

> **Branch `smart-vest` (mulai 01-01-2027):** kacamata + pocket device diganti smart vest + band. Rencana, kontrak data,
> dan status tiap langkah: **[SMART_VEST.md](SMART_VEST.md)**. Isi di bawah adalah keadaan sistem lama (branch `final`).
> 01-01-2027: software vest selesai ditulis (kamera USB, band BLE, dashboard, otomasi, skrip hotspot/audio, dua firmware).
> 131 unit test lulus dan alur penuh jalan dengan `tools/fake_vest.py`; **belum diuji di hardware**. Langkah
> berikutnya: SMART_VEST.md bagian 9, mulai dari `deploy/check_i2s.sh`.
> 01-01-2027: YOLO dipisah ke proses sendiri, batas CPU, fps adaptif, rem termal bertahap, pustaka web lokal, dan HTTPS
> di hotspot (satu alamat). 146 unit test lulus; **belum diuji di Orange Pi**. Nilai termal di bawah (75/68 °C) sudah lama.
> 01-01-2027: aplikasi Android (`android/`, tahap A dan B) selesai ditulis, 148 unit test vest + 9 test inti APK lulus.
> **Belum diuji di HP sungguhan.** Build otomatis di GitHub Actions belum bisa jalan: akun GitHub terkunci karena tagihan.
> 01-01-2027: mikrofon XIAO (dengar langsung, rekaman alarm, deteksi teriakan) dan lokasi dari HP anak selesai ditulis di vest,
> firmware kamera 3.1.0, dan APK. **Belum diuji di perangkat.** Deteksi "tolong" menunggu rekaman ±30 orang.
> 191 unit test vest + 13 test inti APK lulus. APK 1.0.2 dicoba di emulator Android 14 dengan vest simulasi: pasangkan, izin, lokasi,
> tombol darurat (termasuk saat vest mati lalu hidup lagi), dilepas dari dashboard. Pemindaian BLE tidak bisa dicoba di emulator.
> Diperbaiki juga: HP menganggap vest hilang saat sambungan diam ditutup server (ada sejak APK 1.0.1; `KEEP_ALIVE_S` di `api/tls.py`).
> Rancangan dan hasil ukur: [RANCANGAN_HP_ANAK_DAN_SUARA.md](RANCANGAN_HP_ANAK_DAN_SUARA.md).
> 01-01-2027: APK 1.0.3 dan vest: semua halaman terbuka saat vest offline, login per HP (pengelola/pemantau), panggilan darurat dua arah
> dengan sirene di HP orang tua (vest diam), pairing band dari aplikasi, dan YOLO dibantu HP di hotspot. Menggantikan keputusan
> lama "vest berbunyi saat darurat". 227 unit test vest + 16 test inti APK lulus; dashboard dicoba di Chromium dengan vest simulasi.
> APK dicoba di emulator Android 14: pilih peran, HP anak (pairing, darurat dua arah, toggle, "Telepon orang tua"), sirene + notifikasi
> Jawab, rekaman tak terjawab tersimpan di HP, dan rantai YOLO dengan model mini. Dashboard **di dalam APK** belum pernah terlihat jalan:
> WebView emulator itu crash bahkan di halaman kosong, jadi periksa itu pertama kali di HP.
> 01-01-2027: APK 1.0.4, vest, dan firmware kamera 3.2.0: semua HP bisa membantu YOLO (HP anak didahulukan, atau dipilih manual) dengan
> pengaturan per HP di menu Perangkat, termasuk saat layar mati; fps dan resolusi stream XIAO diatur dari halaman Tuning Kamera.
> 232 unit test vest + 16 test inti APK lulus, firmware berhasil di-build, dashboard dicoba di Chromium dengan vest simulasi.
> Emulator Android 14 (model mini, batas waktu vest simulasi dilonggarkan): HP anak membantu saat layar mati, berhenti dan mulai lagi sesuai
> baterai, suhu, dicas, dan panggilan darurat; HP orang tua membantu dari layanan alarm tanpa aplikasi terbuka.
> **Belum diuji di perangkat**, urutannya di TODO.md bagian H.
> 01-01-2027: semua kode diperiksa empat pemeriksa tanpa riwayat obrolan, lalu temuan software-nya diperbaiki (APK 1.0.5). Keputusan user:
> tombol vest hanya mematikan panggilan yang dinyalakannya sendiri; penjawab yang pergi tanpa menandai aman membuat semua HP berdering lagi
> setelah 10 detik; tombol panic jenis **NO**. Yang berubah: kontrak `/ws/alarm` (`after`/`seq`) dan panggilan (`ring`, `why`, ping), event
> `fault` dan `child_battery`, pengawas systemd, batas login, antrean Telegram dan notifikasi yang tidak macet, dan skrip pemasangan.
> Kontrak: SMART_VEST.md 7.2 dan 7.2b. Panduan pasang utuh: **[PASANG.md](PASANG.md)**. **Belum diuji di perangkat.**
> 267 unit test vest + 16 test inti APK lulus; dashboard dicoba di Chromium dengan vest simulasi; skrip hotspot dicoba dengan NetworkManager.
> Emulator Android 14: sirene, diamkan, berdering lagi, dan panggilan HP anak yang dilanjutkan setelah aplikasinya dimatikan paksa.
> Urusan hardware yang tersisa: shunt INA219 (PASANG.md bagian 0).
> 01-01-2027: semua halaman dashboard diuji di browser dengan vest simulasi. 13 masalah ditemukan dan diperbaiki (APK 1.0.6): "Tandai semua"
> tidak lagi mengakhiri panggilan darurat, ambang terbalik dan nomor telepon salah ditolak, ketukan ganda tidak mengirim dua kali, saat vest
> offline perubahan langsung gagal dan tidak dikirim, dan pengaturan yang belum disimpan diingatkan. Halaman yang bertanda DESAIN SEMENTARA
> dipoles tanpa mengubah warna, huruf, dan susunan prototipe; Detail Perangkat kini menaruh yang perlu diperiksa paling atas.
> 286 unit test vest + 16 test inti APK lulus. **Belum diuji di perangkat.** Peta belum bisa dilihat di sini karena alamat petanya diblokir.
> 01-01-2027, keputusan user: celurit, parang, dan tongkat tidak dideteksi lagi; baterai vest 3000 mAh (`power.capacity_mah`); INA219 tetap di
> sisi baterai (K11 selesai), akibatnya shunt-nya perlu diganti; token bot Telegram sudah diganti.
> 02-01-2027, branch `fitur-perkelahian` (dari `smart-vest`, yang menjadi titik aman): rancangan deteksi perkelahian di depan kamera dan
> perekaman "tolong" disetujui user, **belum ada kode**. Langkah pertama: ukur MoViNet-A0-Stream di Orange Pi.
> Empat pemeriksa mandiri menemukan tiga penghambat; ketiganya sudah diputuskan user dan masuk rancangan (bagian 13).
> Rancangan: [RANCANGAN_PERKELAHIAN_DAN_TOLONG.md](RANCANGAN_PERKELAHIAN_DAN_TOLONG.md).
> Daftar pekerjaan (panas CPU, web lancar, aplikasi HP): **[TODO.md](TODO.md)**.
> 02-01-2027, `fitur-perkelahian`: P1a (ekspor + alat ukur), alat rekam dan evaluasi (P1b/P3), skrip latih (P4), dan P5 (event `fight`, alarm gabungan,
> klip MP4, sakelar di menu Perangkat) selesai ditulis. 332 unit test lulus; alur kamera → `fight` → `distress` → klip jalan dengan `fake_vest.py` dan
> model tiruan. **Belum ada model terlatih, belum diuji di Orange Pi, vest, atau HP.** Mode HP dan Gabungan belum bisa dipilih (menunggu P6).
> Berikutnya: P1 di Orange Pi dan P1b. Lisensi data publik pengganti RWF-2000 belum terverifikasi.
> 02-01-2027, `fitur-perkelahian`: delapan bug hasil pemeriksaan diperbaiki, 349 unit test lulus. Yang terpenting: jeda catatan `fight` (60 s, bisa diubah di
> dashboard) tidak lagi membisukan sirene. Perkelahian yang tidak terlihat selama 10 s (`SAME_S`, awal) lalu muncul lagi dihitung kejadian baru; satu kejadian
> beralarm sekali. Lainnya: klip panjang memuat awalnya dan searah dengan dashboard, adegan tanpa gambar tidak dihitung terlewat.

---

## 1. Ringkasan status

| Bagian | Status | Teruji di mana |
|---|---|---|
| `sbc/` program pocket device (M4–M7b) | Kode lengkap | Orange Pi (Arch Linux ARM): 31 unit test lulus. **28-11-2026: berjalan sebagai service systemd** (`guardian.service` enabled). Speaker Bluetooth terverifikasi; INA219 kalibrasi terverifikasi (wiring belum final); uji event satu per satu **belum** |
| `kamera esp32s3/` firmware kacamata (M1–M2) | Kode lengkap, fw 2.0.0 | **Terverifikasi 27-11-2026**: stream MJPEG tampil di browser, MQTT `online`/`hr`/`status`/`camera/state` diterima di Orange Pi |
| Model senjata (M8) | **v6 terpasang (12-12-2026)**: `sbc/models/yolov5n_gunting_pisau_v6.onnx`, **2 kelas `gunting, pisau`** (urutan sama dengan v5; dari `model/hasil_v6/`, 150 epoch dari yolov5n.pt, `data_v6.yaml`). Val: mAP50 **0.775** (gunting 0.713, pisau 0.830), P 0.83, R 0.71. Test: mAP50 **0.418** (gunting 0.469, pisau **0.367**; v5 0.256 dengan pisau 0.010). **Riwayat semua versi + hash + cara rollback: [MODELS.md](MODELS.md)**. Cadangan: v5 `yolov5n_gunting_pisau_v5.onnx`, v4, v3, v2, v1, v0 | Benchmark Orange Pi v6 (ONNX, 2 thread, 320): infer 209 ms, total 218 ms, **4.6 FPS**, RAM 114 MB (CPU 71 → 82 °C). Belum diuji live dengan kacamata |
| Model senjata v2/s2 (arsip) | **Tahap 2, aktif 02-12 → 04-12-2026**: `sbc/models/yolov5n_weapon_s2.onnx` (fine-tune dari s1 multi, `data_s2.yaml`, run `model/runs/weapon_v5n_s2_multi`). Val s2: mAP50 **0.723** (pisau 0.858, celurit 0.799, gunting 0.714, **parang_golok 0.520** — kini ada data), mAP50-95 0.39, P 0.81, R 0.63; `tongkat_pemukul` masih tanpa data. Catatan: best = **epoch 0**, lalu berhenti oleh patience 20 di epoch 21 (fine-tune justru menurunkan metrik; coba lr0 lebih kecil/freeze). Run `weapon_v5n_s2_multi_test`: mAP50 0.151 (pisau 0.000, gunting 0.303) — sumber test set perlu dipastikan. Cadangan: `yolov5n_weapon_multi.onnx` (s1, 4 kelas efektif 3) dan `yolov5n_weapon.onnx` (1 kelas) | Benchmark Orange Pi (ONNX, 2 thread, 320): infer 197 ms, total 205 ms, **4.9 FPS**, RAM 112 MB. Belum diuji dengan kacamata |
| Model senjata s1 (arsip) | **Tahap 1 multi-kelas terpasang (30-11-2026)**: `sbc/models/yolov5n_weapon_multi.onnx` (5 kelas `pisau, celurit, parang_golok, gunting, tongkat_pemukul`, notebook `sbc/models/train_multiclass.ipynb`), output [1, 6300, 10]; `config.yaml` sudah diarahkan ke model ini. Val (data publik): mAP50 **0.832** (pisau 0.885, gunting 0.819, celurit 0.792), mAP50-95 ≈ 0.48, P ≈ 0.87, R ≈ 0.73 (lebih rendah dari model 1 kelas: mAP50 0.904, R 0.82). **`parang_golok` dan `tongkat_pemukul` tidak punya label sama sekali** (baris/kolom kosong di confusion matrix), jadi kedua kelas itu belum dilatih; cek output sel 2b. Confusion matrix (conf 0.25): terlewat celurit 27 %, gunting 22 %, pisau 14 %; 77 % false positive di latar adalah `pisau`. Kurva konvergen sejak ±epoch 110 (epoch lebih banyak tidak membantu; butuh data). Model lama 1 kelas `yolov5n_weapon.onnx` (mAP50 0.904) disimpan sebagai cadangan | Benchmark Orange Pi (ONNX, 2 thread, 320): infer 193 ms (p95 201), total 201 ms, **5.0 FPS** (> max_fps 3), RAM 118 MB, suhu 67 → 75 °C. Belum diuji dengan kacamata |
| Jaringan (M3) | **Berubah dari plan**, lihat bagian 2 | **Berjalan**: Wi-Fi `SAFE`, mDNS `guardian.local` ↔ `guardian-glasses.local`, broker `0.0.0.0:1883` |

### Hasil uji integrasi ESP ↔ Orange Pi (27-11-2026)
- OS Orange Pi ternyata **Arch Linux ARM** (setup: `deploy/setup_arch.sh`, bukan `setup_pi.sh`). mDNS lewat
  **systemd-resolved** (avahi tidak dipakai). Hostname diganti `teen-pc` → `guardian`.
- Sensor kamera terdeteksi **OV3660** (bukan OV2640). `camera/state` cocok dengan `camera.sensor` di config.yaml, `errors` kosong.
- Stream 15–28 fps QVGA (target M1 ≥ 10 fps terpenuhi). RSSI −44..−49 dBm, baterai kacamata ~3.96 V.
- Heart rate: tanpa jari `ir` ≈ 1 000, menempel `ir` ≈ 101 000–103 000 (di bawah jenuh 250 000), bpm 77–96 stabil
  setelah ±10 s. Saat jari baru ditempel `ir` sempat 50 014 (tepat di ambang 50 000) → `finger` bisa berkedip sesaat.

### Milestone (plan.md bagian 11)
| # | Status |
|---|---|
| M0 Setup Orange Pi, SSH, Tailscale, venv, Mosquitto | **Sebagian**: SSH, venv, Mosquitto, hostname `guardian`, linger user `teen`, **Tailscale** (28-11: `guardian.tail872fdf.ts.net` / 100.93.117.74, operator `teen`, **Funnel** `tailscale funnel --bg 8000` → https://guardian.tail872fdf.ts.net **publik di internet**, HP tidak perlu Tailscale) selesai. `.env`: password web (bcrypt) + `SESSION_SECRET` terisi; terverifikasi lewat jalur publik: API/stream/snapshot 401, WS 403, password salah 401. **Telegram** (bot @teenguardian_bot → grup "teen guardian" `-5407282686`) selesai 28-11. Sisa M0: tidak ada |
| M1 Firmware kamera MJPEG | **Selesai** (15–28 fps QVGA) |
| M2 Firmware MAX30102 + MQTT + LWT + tuning | **Sebagian**: hr/status/online/camera/state jalan. Sisa: uji `camera/set` (+ error), LWT saat daya dicabut |
| M3 Jaringan | Diganti: Wi-Fi modem + mDNS (bagian 2) |
| M4 Ingest + LED + simulator | Kode jadi. INA219: rumus R100 terverifikasi, tampilan pakai moving average; **28-11 terbaca 0.00 V** (VIN lepas?) dan arus beban Pi belum lewat shunt (K11). Sisa: uji LED, panic, GPS fix di luar, V/A vs multimeter |
| M5 Preprocess + YOLOv5n + benchmark | Kode jadi; perlu `yolov5n.onnx` COCO + `bench_detector.py` |
| M6 Event engine + Telegram + speaker + LED | Kode jadi. **Speaker selesai** (Bluetooth HW-BT, lihat bagian 5). **Telegram terkirim** (alarm `glasses_offline` 28-11 diterima). Sisa: uji tiap event, outbox, shutdown dengan nilai palsu |
| M7 Web + PWA | **Sebagian (28-11)**: dibuka dari HP lewat Funnel (data seluler) + login, **PWA ter-install** di HP. Sisa: cek semua halaman 8.2, alarm < 2 dtk |
| M7b Rekam dataset | Kode jadi (tervalidasi di smoke test laptop) |
| M8 Model terlatih | v0 → v1 (s1) → v2 (s2) → v3 pisau+gunting → v4 gunting → v5 gunting+pisau → **v6 gunting+pisau aktif** (12-12, [MODELS.md](MODELS.md)). Sisa: uji live dengan kacamata, ukur alarm palsu (rekaman tanpa gunting), data primer + metrik test primer |
| M9 Integrasi + systemd + uji lapangan | **Sebagian**: service systemd enabled & jalan (28-11-2026). Sisa: uji reboot, uji 1 jam tanpa crash, ukur daya/durasi baterai, suhu |

---

## 2. Keputusan yang menyimpang dari plan.md

| Topik | plan.md | Sekarang | Alasan |
|---|---|---|---|
| Jaringan lokal | Orange Pi jadi AP `guardian-ap`, subnet `192.168.50.0/24`, IP statis | **Wi-Fi bawaan modem USB 4G** (SSID `SAFE`). Orange Pi, kacamata, dan HP semua jadi klien modem. IP dari DHCP modem | Modem sudah memancarkan Wi-Fi; `wlan0` Orange Pi bebas |
| Penemuan alamat | IP statis | **mDNS**: Orange Pi = `guardian.local`, kacamata = `guardian-glasses.local` | IP DHCP berubah-ubah |
| Akses web | Tailscale (perangkat di tailnet) | **Tailscale Funnel = publik**, dilindungi password web (cookie 30 hari). Matikan: `tailscale funnel --https=443 off` | HP pemakai/keluarga tidak perlu app Tailscale |
| Mosquitto | listener `127.0.0.1` + `192.168.50.1` | `listener 1883 0.0.0.0` (`sbc/deploy/mosquitto-guardian.conf`) | IP Orange Pi tidak tetap. Konsekuensi: broker tanpa password terbuka di Wi-Fi modem dan Tailscale |
| Pin baterai kacamata | A0 / GPIO1 | **GPIO4 (D3)**, divider 2×100k | Mengikuti wiring lama |
| Bagian 3 plan.md (`nmcli hotspot`) | Dipakai | **Tidak dipakai**; plan.md belum diperbarui | – |

### Keputusan terbuka yang sudah dijawab user
- K1: YOLOv5n 320.
- K2: ONNX Runtime default, NCNN opsional (`vision.backend`). Putuskan final setelah benchmark M5.
- K13 (27-11-2026, **diganti 29-11-2026**: kelas dipisah jadi `pisau, celurit, parang_golok, gunting, tongkat_pemukul`): semula **satu kelas `senjata_tajam`** untuk training; labeling primer tetap rinci. `config.yaml`
  `vision.names/classes` sudah diset `[senjata_tajam]`.
- K14 (sebagian, 27-11-2026): **tahap 1 data publik** (Roboflow + negatif COCO) di **Google Colab**, data primer
  kacamata menyusul untuk fine-tune tahap 2. Target jumlah/jadwal 9A.5 dan 9A.11 belum ditetapkan.
- K3 (27-11-2026): pin header ditetapkan, lihat `docs/WIRING.md`. INA219 → TWI1 pin 3/5, GPS → UART5 pin 11/13
  (`/dev/ttyS5`), panic → PI0 pin 29 (line 256), LED R/G/B → PI15/PI2/PI16 pin 31/35/37 (line 271/258/272).
  Overlay `pi-i2c1` + `ph-uart5` lewat `FDTOVERLAYS` di extlinux. Overlay aktif (27-11-2026): TWI1 = `i2c-2`, `ttyS5` = UART5 asli. INA219 terdeteksi 0x40 di bus 2, GPS mengirim NMEA (belum fix di dalam ruangan).
- K10: baterai pocket device **Li-ion 1S** (`power.cells: 1`), kurva 4.20=100, 3.85=60, 3.70=30, 3.50=10, 3.30=0.

### Keputusan yang masih terbuka (tanyakan user sebelum memutuskan)
K4 resolusi QVGA vs VGA, K5 ambang HR (sementara 120/45 bpm, sustain 10 s),
K6 klip video, K7 isi suara (sementara beep placeholder dari `tools/make_sounds.py`), K8 retensi (sementara 7 hari),
K9 rangkaian LED (sementara tabel 7.1b apa adanya), K12 preset kamera (hanya `default`),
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

### 4.0k Notifikasi HP / Web Push (17-12-2026, kode + unit test jadi, **belum diuji di HP**)
- Keputusan user: **setiap pop-up alarm harus menjadi notifikasi HP**, juga saat aplikasi ditutup. Syaratnya sama persis
  dengan pop-up: event `severity >= 2` (`POPUP_MIN_SEVERITY` di `outputs/webpush.py` = `onEvent` di `web/app.js`; dijaga
  `tests/test_webpush.py`). Termasuk event uji dan event aturan kustom bertingkat ≥ 2. Didengar dari bus `event`, jadi
  tidak bergantung pada otomasi aktif/nonaktif.
- Server: `outputs/webpush.py` (pywebpush + VAPID; kunci dibuat otomatis di `data/vapid_private.pem`; `Urgency: high`,
  TTL 24 jam; internet putus → antre, dicoba ulang tiap 30 dtk, dibuang setelah 6 jam; 404/410 → langganan dihapus).
  Tabel `push_subs`. API (perlu login): `GET /api/push`, `POST /api/push/subscribe|unsubscribe|test`. Config `webpush:`.
- Web: kartu **Pengaturan → Notifikasi HP** (Aktifkan di HP ini / Kirim uji / Matikan); `sw.js` menampilkan notifikasi
  (getar, tetap tampil sampai diketuk) dan saat diketuk membuka aplikasi langsung ke pop-up alarm event itu
  (`/?alarm=<id>`). HP yang pernah mengaktifkan didaftarkan ulang otomatis tiap aplikasi dibuka.
- Syarat: dibuka lewat **https://guardian.tail872fdf.ts.net** (bukan `http://guardian.local`); iPhone iOS 16.4+ dan
  harus dipasang ke layar utama; Orange Pi perlu internet saat mengirim. HP Xiaomi/Oppo dsb.: matikan optimasi baterai Chrome.
- **Pasang di Orange Pi**: `git pull`, `cd sbc && .venv/bin/pip install pywebpush`, `sudo systemctl restart guardian`.
  Uji: buka situs https di HP → Pengaturan → Aktifkan → Kirim uji; lalu tutup aplikasi → Simulasikan kejadian (dari
  perangkat lain) → notifikasi harus muncul; ketuk → pop-up alarm event itu.
- Belum: foto snapshot di notifikasi (gambar butuh cookie login), menutup notifikasi di HP lain saat alarm di-ack.

### 4.0j Training v7 gunting+pisau (16-12-2026, laptop + vast.ai; dibawa dari branch `local-laptop`)
- Skrip: `model/local/train_v7.py` (impor `train_v6.py`, `train_v5.py`), `model/remote_train_v7.sh`,
  `model/remote_train_v7final.sh`, `model/autolabel.py` (pra-label frame baru untuk Roboflow). Dataset, venv, `work/`
  dan `dataset_raw/` tidak ikut git (lihat `.gitignore`); hanya ada di laptop.
- Data: v5 (gunting saja) + `model/sajam.v3-manual-aurel-bersih.yolov5pytorch.zip` (label manual S009/S010; ±140 frame
  dengan pisau kedua tak berlabel dibuang, daftar `dataset_raw/cek_label_sajam_v3.txt`) + dataset sekunder Roboflow.
  Val hanya data primer. Versi dikunci di server: `yolov5@33ae15e` + `ultralytics==8.4.220`.
- **Oversampling v3–v6 tidak pernah berjalan** (YOLOv5 membuang path ganda di daftar train); v7 memakai salinan/hardlink.
- **A/B data sekunder** (test S004+S008+S009 utuh, mAP50): dengan sekunder gunting 0.697 / pisau 0.242, tanpa sekunder
  0.603 / 0.235 → **data sekunder dipakai**. Simulasi runtime (conf 0.45, 3-dari-5): gunting S004 0.65, S008 0.27,
  S009 0.67 (v6 di S004/S008: 0.56 / 0.16); alarm palsu ≤ 0.06.
- **Pisau belum menggeneralisasi ke sesi baru**: recall S009 0.14 (pisau primer hanya dari S010; latar S009 kain hijau,
  S010 kardus/kayu; bukan masalah ukuran atau tertukar kelas). Perlu 2–3 sesi pisau dengan latar dan pisau beragam.
- **Run final** (semua sesi dilatih, tanpa test): `prepare --test-sess ""` → train 5540 gambar (gunting 3145, pisau 1766),
  val 984. Hasil di `model/local/work/hasil_v7final/sec1/` (onnx `yolov5n_gunting_pisau_v7_sec1.onnx`). Sisa: cek
  metrik val, pasang ke `sbc/models/` + `config.yaml` + catat di `MODELS.md`, uji live.
- vast.ai: host jauh (mis. Los Angeles) bisa membuat upload dari Indonesia ±3 KB/s → unggah zip ke Google Drive lalu
  `gdown` di server; bila SSH langsung putus, pakai **Proxy ssh** dari tombol `>_`.

### 4.0i Dashboard GUIDEO (15-12-2026, teruji di Chromium, **belum diuji di HP**)
- Desain baru menggantikan dashboard lama di `/`. Dashboard lama tetap di `/lama/`; **hapus `sbc/web/lama/`** (dan ujinya di
  `tests/test_web.py`) setelah yang baru teruji di HP. Acuan desain (GSM): `docs/guideo-prototype.html`.
- Keputusan user: Otomasi tetap Blockly (form sederhana dibuang), video 4:3 utuh, status perangkat di sidebar → Detail.
- **Desain sementara, menunggu revisi user** (cari `DESAIN SEMENTARA` di `index.html`/`style.css`): pop-up alarm + pengingat alarm
  di Live, Tuning Kamera, Detail, bingkai editor blok + log aturan.
- Perilaku baru: alarm diantrekan (terparah dulu) dan yang terlewat saat koneksi putus muncul setelah pulih; detak jantung/video lama
  tidak ditampilkan sebagai kondisi sekarang; zona bisa diedit.
- Uji: server asli + simulator kacamata/GPS (Telegram, speaker, INA219 dimatikan). **Sisa uji HP**: bicara langsung, rekam suara,
  Blockly dengan sentuhan, pembaruan PWA ter-install (nama/ikon mungkin baru berubah setelah pasang ulang).
- Paket demo di `export/` masih versi dashboard lama; perbarui dengan `tools/export_demo.py` bila perlu.

### 4.0h Model v6 gunting+pisau (12-12-2026)
- `config.yaml` → `yolov5n_gunting_pisau_v6.onnx`; `names/classes` tetap `[gunting, pisau]` (metadata ONNX sama dengan v5).
- Sisa: `sudo systemctl start guardian` (service **inactive** saat integrasi), cek log `detector siap: yolov5n_gunting_pisau_v6.onnx`,
  uji live dengan kacamata, ukur alarm palsu di latar tanpa senjata.

### 4.0g Model v5 gunting+pisau (08-12-2026)
- `config.yaml` → `yolov5n_gunting_pisau_v5.onnx`, `names/classes: [gunting, pisau]` (urutan sesuai metadata ONNX,
  kebalikan v3). Pisau kembali memicu `weapon`. 95 unit test lulus. Benchmark 4.8 FPS (v4 5.0).
- Sisa: `sudo systemctl start guardian` (service **inactive** saat integrasi), cek log `detector siap: yolov5n_gunting_pisau_v5.onnx`,
  uji gunting dan pisau di depan kacamata, ukur alarm palsu (val: banyak FP di latar), cek label set test pisau.

### 4.0f Model v4 gunting (04-12-2026 sore)
- `config.yaml` → `yolov5n_gunting_v4.onnx`, `names/classes: [gunting]`. Pilihan user: ganti v3 (bukan dua model sekaligus);
  konsekuensinya pisau tidak terdeteksi. 95 unit test lulus. Benchmark sama dengan v3 (5.0 FPS).
- Cek di frame rekaman `S006_gunting3`: v4 mendeteksi gunting di 16/41 frame, v3 di 8/41 (bias: S006 kemungkinan ikut training).
- Sisa: `sudo systemctl start guardian` (service **inactive** saat integrasi), cek log `detector siap: yolov5n_gunting_v4.onnx`,
  uji gunting di depan kacamata, rekam sesi tanpa gunting untuk mengukur alarm palsu.

### 4.0e Model v3 pisau+gunting (04-12-2026)
- `config.yaml` → `yolov5n_pisau_gunting_v3.onnx`, `names/classes: [pisau, gunting]`. Baris v2 disimpan sebagai komentar.
- `vision/detector.py`: nama kelas diambil dari metadata ONNX bila jumlah `vision.names` tidak cocok dengan model
  (cegah label tertukar saat ganti model). Unit test baru; total 95 lulus.
- Sisa: restart `guardian` (service sedang **inactive** saat integrasi), cek log `detector siap: yolov5n_pisau_gunting_v3.onnx`,
  uji pisau/gunting di depan kacamata (deteksi, temporal 3/5, alarm), cek ulang label set test v3/v2 (indeks kelas).
  Celurit/parang/tongkat memang dilepas (keputusan user 01-01-2027).

### 4.0 Prioritas per 28-11-2026
1. Commit perubahan yang menumpuk (power, speaker, Bluetooth, WIRING.md, dll.).
2. ~~`.env` lengkap~~ (Telegram → grup teen guardian, 28-11, terverifikasi setelah restart). ~~Revoke token bot~~ selesai (user, 01-01-2027).
3. ~~Tailscale + Funnel + password web + PWA di HP~~ selesai (28-11).
4. Nyalakan kacamata dan pastikan `guardian-glasses.local` resolve (28-11 gagal: "Temporary failure in name resolution").
5. Perbaiki wiring INA219 (0.00 V); K11 sudah diputuskan (sisi baterai, 01-01-2027); ukur V/A dengan multimeter.
6. Uji tiap event M6 (web: Pengaturan → Simulasikan event) + LED + panic + GPS di luar ruangan.
7. M9: **reboot test** (lihat 4.0a), uji 1 jam, ukur daya & suhu.

### 4.0b Aturan kustom (Blockly) + pustaka suara (28-11-2026, **berjalan di HP**)
Keputusan user: editor **Blockly asli**; saat aktif aturan kustom **mengganti total** aksi default (editor
diisi template yang meniru default persis, diuji setara per event); suara baru dari **upload file** dan **rekam mikrofon HP**.
- Tab web **Otomasi**: saklar aktif (nonaktif = default), editor blok (Blockly 11.2.1 dari unpkg, lazy-load), log eksekusi,
  pustaka suara (▶ di HP, 🔊 di perangkat, hapus, upload, rekam). Disimpan di DB `settings.automation`.
- Pemicu: KETIKA event / KETIKA kondisi (sustain + jeda ulang, dicek 1 Hz) / KETIKA sistem menyala. Aksi: putar/hentikan
  suara, alarm, LED sementara, tunggu, catat event (`custom`), Telegram notifikasi event/teks/foto/lokasi, if/else, ulangi.
- Pengaman: whitelist blok di server (kode Blockly tidak dieksekusi), maks 2000 langkah & 300 s tunggu per eksekusi,
  workspace tersimpan rusak → default; peringatan bila panic tidak mengirim Telegram; shutdown baterai selalu kirim pesan.
- Teruji: 53 unit test (22 baru), API in-process (upload/409/traversal/validasi), konversi mp3/webm/m4a/ogg (m4a moov-di-akhir).
  **Teruji di HP (28-11)**: editor tampil (tema gelap, zoom/trash dari unpkg media, layar penuh, Rapikan), upload suara
  `★ larii`, aturan panic kustom terpicu dan tercatat di log eksekusi.
  Catatan: CSS lama sempat ter-cache di PWA → aset web kini `?v=N` + `Cache-Control: no-cache` (`NoCacheStatic` di `api/main.py`);
  naikkan `?v=` di index.html + `CACHE` di sw.js setiap mengubah web.

### 4.0c Volume + bicara langsung (28-11-2026, kode jadi, belum diuji dari HP)
- Pengukuran: sink PulseAudio HW-BT 100 % dengan flag `HARDWARE` (= volume AVRCP amplifier juga maks) → volume software
  sudah mentok. `panic.wav` −7,5 LUFS; rekaman `larii` −13,2 LUFS puncak 0 dB. Bila masih kurang: knob/gain fisik
  amplifier, tegangan suplai amplifier, speaker lebih efisien (hardware).
- **Penguatan otomatis** semua suara kustom (rekam + upload; keputusan user): high-pass 150 Hz, potong hening tepi,
  penguatan bertahap 0–12 dB + limiter sampai `automation.sound_target_lufs` (−10). Tombol 📢 Keraskan untuk suara lama.
  Uji salinan larii: −13,2 → −9,9 LUFS (+6 dB), hening tepi 3,7 → 1,8 s.
- **Bicara langsung** (tab Live, tombol 🎙 tahan-untuk-bicara; keputusan user): satu arah (sisi anak tidak punya mikrofon),
  satu pembicara sekaligus, maks 120 s, idle 3 s, dicampur dengan alarm oleh PulseAudio, LED cyan selama bicara,
  chip "orang tua bicara" di aplikasi. Butuh HTTPS (Funnel), tidak jalan di `http://guardian.local`.
  Teruji: unit test (59 total), aplay sungguhan ke HW-BT (1 s nada, tanpa error). **Belum**: uji dari HP, ukur jeda.
- **Nada siap + anti-terpotong (amplifier BT)** (28-11-2026, keputusan user): penyebab awal suara terpotong =
  PulseAudio `module-suspend-on-idle` men-suspend sink BT setelah ±5 s hening, amplifier lalu butuh waktu bangun.
  Solusi: `BtKeepalive` (`outputs/bt_audio.py`) membuka stream derau ±1 LSB terus-menerus ke sink BT (`PULSE_SINK`),
  mengikuti putus/sambung BT; ditambah `speaker.preroll_ms` (250) hening di awal tiap suara. Nada `sounds/ready.wav`
  (arpeggio C-E-G-C, `tools/make_sounds.py ready.wav`) diputar sekali saat start setelah BT siap dan kacamata online
  (maks tunggu 60 s). Teruji: sink tetap RUNNING dengan keepalive (HW-BT sungguhan), aplay pre-roll rc 0, 61 unit test.
  **Belum**: uji telinga setelah hening lama; konsumsi daya tambahan keepalive belum diukur.
  **29-11-2026: keepalive DIMATIKAN** (`keepalive: false`, `preroll_ms: 1200`). Wi-Fi dan BT di UWE5622 berbagi satu
  antena (`WCN: get_board_ant_num [one_ant]`); A2DP terus-menerus → `sprdwl: tx timeout drop`, SSH/Tailscale putus.
  Modem `SAFE` hanya 2,4 GHz (kanal 3), jadi pindah ke 5 GHz tidak mungkin. Akibat pre-roll: tiap suara telat ±1,2 s.
  Solusi permanen (keputusan user, belum dipilih): dongle BT USB berantena sendiri, atau speaker kabel (USB/I2S).
- **Tombol panic**: tombol vest jenis **NO** (keputusan user 01-01-2027, `button_type: no`). Tombol lama (29-11-2026) **NC** → dulu terdeteksi saat dilepas.
  `panic.button_type: nc|no`; kedua tepi dipantau; filter noise: debounce kernel `debounce_ms` (20) + level "ditekan"
  harus stabil `confirm_ms` (100) dicek tiap 5 ms; pulsa lebih pendek dihitung `noise_count`. Status di web (chip
  "tombol panic siap/DITEKAN/error", jumlah noise, tekanan terakhir). Pull-up luar 10 k ke 3V3 sudah dipasang user.
  **Belum**: uji di hardware setelah restart.
- **Vision terlalu panas** (29-11-2026): CPU 86 °C + throttling, load 7, vision hanya 3–4 fps. Penyebab utama:
  ONNX Runtime spin-wait di sela inferensi. Perbaikan: `allow_spinning=0` (`vision/detector.py`), `threads: 2`,
  `max_fps: 3`, rem termal `vision.thermal` (≥75 °C → 1,5 fps, ≤68 °C pulih; chip "vision diperlambat" di web),
  encode JPEG hanya bila ada penonton/deteksi (`pipeline.VIEW_TIMEOUT_S`). Ukuran di 3 fps (yolov5n_weapon 320):
  4 thread spin 299 % CPU/144 ms → 4 thread tanpa spin 137 %/141 ms → 2 thread tanpa spin 113 %/201 ms.
  Masih disarankan heatsink + kipas. NCNN (K2) belum dicoba.
- **Suhu CPU** di tab Live (kartu "Suhu CPU pocket device"): `status.host` dari `/sys/class/thermal` zona `cpu-thermal`
  + beban 1 menit + RAM terpakai. Kuning ≥ 70 °C, merah ≥ 80 °C. Saat dicek (vision jalan): ±68–70 °C, RAM 80 %.

### 4.0d Preview video delay rendah (30-11-2026, kode + unit test jadi, **belum diuji dari browser**)
Masalah: preview ikut fps vision (1–3 fps) dan tertinggal selama decode+preprocess+inferensi+encode; MJPEG web
juga `sleep` tetap dan frame bisa menumpuk di TCP bila koneksi lambat. Perubahan:
- Web memakai `GET /api/frame?view=raw|processed&after=<seq>` (pull: frame berikutnya diminta setelah frame ini tampil,
  maks 1 frame di jaringan). `raw` = JPEG langsung dari `StreamReader` (dibangunkan callback, tanpa polling), tidak
  lewat pipeline; dibatasi `api.stream_max_fps` (kini 15). `/api/stream` (MJPEG) tetap ada untuk klien lain.
- Tab Live kini menampilkan **raw** + kotak deteksi di `<canvas>`; pipeline mengirim topik bus/WS `dets`
  (koordinat raw via `Preprocessor.box_to_raw`, membalik rotate/flip/ROI). Kotak hilang bila >1,5 s tanpa pembaruan.
- Pipeline tidak lagi meng-encode raw beranotasi (hemat CPU); snapshot event tetap dari processed beranotasi.
- Uji lokal di Orange Pi (MJPEG palsu 20 fps QVGA + detektor asli + uvicorn, klien `/api/frame`): raw ±12 fps,
  umur frame median **32 ms** (p90 53 ms); processed 3 fps, inferensi ±190 ms. Belum diuji dengan kacamata asli
  (offline) dan browser HP. Catatan: `avahi-daemon` ternyata `disabled`/inactive → `*.local` tidak ter-resolve.

### 4.0a Autostart saat boot (dicek 28-11-2026, **belum diuji dengan reboot sungguhan**)
Rantai yang semuanya `enabled`: Wi-Fi `SAFE` (NetworkManager, autoconnect) → `mosquitto` → `bluetooth` (AutoEnable default)
→ `tailscaled` (Funnel tersimpan, otomatis aktif) → `user@1000` (linger `teen`) → `pulseaudio.socket` →
`guardian.service` (`Restart=always`). Guardian sendiri menyambung HW-BT (bt_audio) dan set sink default.
Cek setelah reboot: `systemctl is-active guardian tailscaled mosquitto`, `journalctl -u guardian -b | grep -E "Bluetooth siap|berjalan"`,
buka https://guardian.tail872fdf.ts.net dari HP. Jangan jalankan `python -m guardian` manual (lihat bagian 5).

**04-12-2026, boot lambat (diagnosis dari journal):** `systemd-networkd-wait-online` ter-enable padahal semua link
`unmanaged` (jaringan dipegang NetworkManager) → timeout 120 s → `network-online.target` baru tercapai ±137 s →
guardian start ±140 s, web listen ±152–165 s. Selama itu Tailscale sudah Running (±34 s) tapi Funnel membalas
`proxy error: dial tcp 127.0.0.1:8000: connection refused` (HP melihat 502/gagal). Nada siap = start guardian + BT
(retry 15 s) + tunggu kacamata (maks 60 s); tidak dipicu akses web (hanya kebetulan waktunya sama).
Perbaikan: `sudo systemctl disable --now systemd-networkd-wait-online` (sudah masuk `deploy/setup_arch.sh`).
Catatan lain: jam sistem mundur ±44 jam sampai NTP sukses (±80–165 s, Orange Pi tanpa RTC berbaterai) → event di
menit pertama bertimestamp salah; 4G sesekali putus (netcheck PUTUS, DNS modem `192.168.100.1` timeout).

### 4.1 Verifikasi kamera tanpa Orange Pi (laptop, bisa kapan saja)
Laptop tersambung ke Wi-Fi `SAFE`, buka `http://guardian-glasses.local:81/stream`, atau IP dari baris serial
`[wifi] stream: http://...`. Pesan `[mqtt] gagal connect` di serial normal selama broker belum ada.
Sebelumnya stream timeout karena `STATIC_IP 192.168.50.10` tidak cocok dengan subnet modem. Sekarang sudah DHCP
(`STATIC_IP ""`), perlu **upload ulang** firmware terbaru (dengan mDNS).

### 4.2 Setup Orange Pi (M0), sistem lama. **Untuk vest pakai [PASANG.md](PASANG.md)**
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

### 4.3 Verifikasi hardware (pin K3 sudah ditetapkan: `docs/WIRING.md`)
| Item | Cara cek |
|---|---|
| `gps.port` | aktifkan overlay UART, `ls /dev/ttyS*`, `cat /dev/ttyS5` |
| `panic.gpio_chip`, `panic.line` | `gpioinfo`, pinout resmi Zero 2W |
| `status_led.lines` (r/g/b berbeda) | `gpioinfo` |
| `power.i2c_bus` | aktifkan overlay I2C, `i2cdetect -y <bus>` → `40` |
| `speaker.device` | **Selesai**: `pulse` + `speaker.bluetooth.mac` (HW-BT). Uji: `tools/check_speaker.py` atau tombol web. USB: `aplay -l` → `plughw:CARD=<nama>,0` |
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
- Ganti `framesize` memutus stream ESP sebentar; `stream_reader` menyambung ulang otomatis.
- PubSubClient (ESP) hanya publish QoS0; `online`/`camera/state` tetap retained, LWT QoS1, keepalive 10 s.
- Kontrak MQTT ESP ↔ SBC: boolean dikirim `0/1`, `framesize` berupa nama (`"QVGA"`). Didokumentasikan di
  `kamera esp32s3/README.md`. Jaga tetap cocok dengan `sbc/guardian/sensors/mqtt_client.py` dan `vision/camera_presets.py`.
- `power.fake_voltage` (uji baterai tanpa INA219) membuat shutdown hanya **dry-run**.
- **27-11-2026: Pi mati 2× saat `python -m guardian`** karena guardian sendiri menjalankan `sudo shutdown -h now` (terlihat di `journalctl -b -1 | grep shutdown`). INA219 di i2c-2 membaca tegangan yang dianggap baterai < 5 %, dan shutdown dipicu dari sampel pertama. Perbaikan: `power.shutdown_enabled: false` sampai INA219 terverifikasi; bacaan di luar 2.5–4.5 V/sel diabaikan (level `invalid`); alarm/shutdown baru boleh setelah `min_samples` sampel. **Sebelum menyalakan lagi shutdown**: ukur tegangan baterai dengan multimeter dan bandingkan dengan `voltage` di web.
- 27-11-2026 14:23: INA219 merespons di i2c-2/0x40 tapi `bus_v` ≈ 0.00–0.02 V → masalah wiring VIN−/GND, bukan kode. Diagnostik data mentah semua sensor: web **Pengaturan → Diagnostik sensor** (`GET /api/debug/sensors`).
- 28-11-2026: rumus kalibrasi INA219 terverifikasi untuk shunt R100 (cal=4194, shunt 1.14 mV = 11.4 mA cocok dengan register). V/A/W yang ditampilkan (log, web, DB) kini moving average `power.avg_window_s` (default 10 s); bacaan sesaat ada di `voltage_raw`/`current_raw`. Arus beban Orange Pi belum lewat shunt (masih trial).
- 28-11-2026: speaker USB C-Media terdeteksi sebagai `card 3: Device` (config pakai nama `CARD=Device`, aman bila nomor berubah). **Port hub 1.3 gagal enumerasi** (dmesg error -32); pakai port lain. Volume kini disetel guardian lewat `amixer -M` sebelum tiap pemutaran (`speaker.volume_pct`, default 100, bisa diubah di web; `mixer_control` otomatis → `Speaker`). Uji speaker: tombol web menunggu hasil aplay dan melaporkan error/volume, atau `tools/check_speaker.py` tanpa guardian. Terverifikasi di perangkat: volume 29% → 100%, test.wav terputar.
- 28-11-2026: soundcard USB bermasalah (wired tidak bunyi) → audio pindah ke **amplifier Bluetooth HW-BT** `2A:6B:A7:97:68:20` (paired+trusted, profil A2DP). `speaker.device: pulse`; sink default PulseAudio = `bluez_sink.2A_6B_A7_97_68_20.a2dp_sink`; volume lewat kontrol `Master` (amixer default → pulse). HW-BT hanya menerima 1 koneksi: putuskan dulu dari laptop/HP lain. Linger `teen` aktif. `guardian/outputs/bt_audio.py` (`speaker.bluetooth.mac`): cek tiap 15 s, sambung ulang bila putus, dan paksa sink default = sink BT (tanpa ini PulseAudio pindah diam-diam ke codec bawaan, terbukti saat uji). Uji speaker (web/`check_speaker.py`) menyambung ulang dulu dan GAGAL bila BT tidak siap. Teruji: putus → tersambung lagi ±16 s di guardian, ±6 s lewat uji speaker. Unit systemd kini butuh `XDG_RUNTIME_DIR=/run/user/<uid>` + `After=user@<uid>.service` (template + setup_arch.sh sudah; unit terpasang ulang 28-11-2026, service enabled dan log "speaker Bluetooth siap").
- **Jangan jalankan `python -m guardian` manual saat service aktif**: dua proses berebut client ID MQTT (saling tendang, "Unspecified error"), GPIO panic (busy) dan port 8000. Hentikan dulu: `sudo systemctl stop guardian`. Log service: `journalctl -u guardian -f`.
- Telegram: bila grup "teen guardian" di-upgrade jadi supergroup, chat ID berubah ke `-100…` → ambil ulang lewat `getUpdates` (kirim `/start@teenguardian_bot` di grup; privacy mode bot hanya meneruskan perintah/mention).
- **28-11-2026: token bot Telegram sempat tercatat di journal** (`httpx` INFO mencetak URL `.../bot<TOKEN>/sendMessage`). Diperbaiki: logger `httpx`/`httpcore` di-set WARNING di `__main__.py`, dan `Telegram._call` menyensor token dari pesan error. Token sudah diganti (user, 01-01-2027).
- Jika `WEB_PASSWORD_HASH` kosong, **tidak ada yang bisa masuk** (sejak 01-01-2027). Uji di komputer tanpa login: `GUARDIAN_NO_LOGIN=1`.
- `hw_gpio.py` mendukung libgpiod Python v2 (`pip install gpiod`) dan v1 (`python3-libgpiod`). Kode hardware
  (gpiod, INA219, GPS UART, aplay) belum pernah dijalankan di perangkat asli, jadi bug di sana paling mungkin muncul.
- Diagnostik clang di VS Code untuk firmware ("Arduino.h not found") bukan error build; yang menentukan `pio run`.
- 11-12-2026: tab Live punya kartu **Sinyal modem 4G** dan **Kecepatan internet** (`sensors/modem.py`, `sensors/speedtest.py`, `POST /api/net/speedtest`, `status.net`). Modem "4G UFI" `192.168.100.1` API `POST /himiapi/json` wajib login → isi `MODEM_USER`/`MODEM_PASSWORD` di `.env`; tanpa itu kartu sinyal kosong. Uji kecepatan (speed.cloudflare.com) memakai kuota ±4 MB, hanya lewat tombol (`network.speedtest.interval_min: 0`). Byte counter `wlan0` sengaja tidak dipakai (tercampur stream kacamata); RSSI Wi-Fi dari driver UWE5622 selalu 0 dBm. **Belum**: login + pembacaan sinyal modem asli (dibuat dari kode JS web modem, teruji dengan modem tiruan).
