# Smart vest: rencana software dan kontrak data

Dibuat 01-01-2027, branch `smart-vest`. **Status: disetujui user 01-01-2027. Kode jadi, belum diuji di hardware.**
Bila bertentangan dengan `plan.md`, `WIRING.md`, atau `PROGRESS.md` bagian 2, dokumen ini yang berlaku untuk smart vest.
Desain fisik: artifact "Smart vest dan band", versi 2.

## 1. Keputusan user (01-01-2027)

| Topik | Keputusan |
|---|---|
| Bentuk | Vest versi 2: satu modul di punggung, kamera + speaker di dada. Kacamata diganti total (tersimpan di `final`) |
| Kamera | XIAO ESP32S3 Sense mengirim video ke Orange Pi lewat **USB**, bukan Wi-Fi |
| Suara | **MAX98357A di punggung**, dikendalikan langsung Orange Pi. Mengganti amplifier Bluetooth HW-BT |
| Detak jantung | Band terpisah (ESP32-C3 + MAX30102) lewat **BLE** |
| Jaringan lokal | **Tenda U11 menjadi AP** 5 GHz untuk SSH, web, dan perangkat lain, karena 2,4 GHz rawan gangguan saat pameran. Internet modem 4G diteruskan ke perangkat di AP |
| Tombol panic | Kodenya tetap disiapkan. **LED status dihapus** |
| Baterai | Li-ion 1S **3000 mAh**, INA219 di **sisi baterai** (01-01-2027). Shunt 0,1 Ω tetap perlu diganti ±0,01 Ω |
| Benda yang dideteksi | Hanya **pisau dan gunting**. Celurit, parang, dan tongkat tidak dideteksi lagi (01-01-2027) |
| Hardware | Ditata user. Belum bisa diakses saat dokumen ini ditulis, jadi semua yang menyentuh hardware **belum teruji** |

## 2. Gambaran

```
XIAO (dada) ──USB──┐
Modem 4G ────USB───┼─ hub ─ Orange Pi (punggung) ─I2S─ MAX98357A ─2 kabel─ speaker (dada)
Tenda U11 ───USB───┘            │ UART GPS · I2C INA219 · GPIO panic
   └─ AP 5 GHz ⇠ HP, laptop     └─ Bluetooth internal ⇠ BLE ⇠ band (pergelangan)
```

Kamera dan band tidak lagi memakai Wi-Fi atau MQTT. Mosquitto sudah dilepas, jadi broker tanpa password
juga ikut hilang. Wi-Fi internal Orange Pi dimatikan supaya antenanya dipakai BLE saja.

## 3. Kontrak kamera: USB serial (CDC)

Dipilih protokol paket di atas USB serial, bukan webcam UVC: video, status, dan pengaturan sensor lewat satu kabel
yang sama, upload firmware tetap lewat port itu, dan build Arduino/PlatformIO sekarang tetap dipakai.
Konsekuensi: kamera tidak muncul sebagai webcam biasa. Kecepatan nyatanya **harus diukur**; kebutuhan QVGA 10 fps
sekitar 100–150 KB/s (perkiraan).

Port: `/dev/guardian-cam` (aturan udev, VID Espressif `303a`).

Satu paket, angka little-endian:

| Byte | Isi |
|---|---|
| 0–3 | penanda `47 44 56 31` (`GDV1`) |
| 4 | jenis |
| 5 | cadangan, 0 |
| 6–7 | nomor urut (u16), untuk menghitung paket hilang |
| 8–11 | panjang isi (u32), maks 262144 |
| 12–15 | CRC32 (zlib) byte 4–11 + isi |
| 16… | isi |

| Jenis | Arah | Isi |
|---|---|---|
| `01` frame | XIAO → Pi | satu JPEG |
| `02` status | XIAO → Pi, 2 s | `{"uptime","heap","cam_ok","fps","dropped","mic_ok","mic_dropped","fw"}` |
| `03` camera state | XIAO → Pi | sama dengan `glasses/camera/state` lama, termasuk `errors`, ditambah `fps` (firmware 3.2.0) |
| `04` log | XIAO → Pi | teks |
| `10` camera set | Pi → XIAO | sama dengan `glasses/camera/set` lama, ditambah `fps` 1–25: laju kirim paling tinggi, bawaan 15 |
| `05` audio | XIAO → Pi | u32 nomor sampel pertama + 512 sampel PCM16 mono 16 kHz. Diam sampai diminta |
| `11` cmd | Pi → XIAO | `{"hello":true}`, `{"stream":bool}`, `{"mic":bool}`, `{"reboot":true}` |

Aturan:
- CRC salah atau panjang tidak masuk akal: buang, lalu cari penanda berikutnya.
- XIAO tidak mengantre frame. Bila USB penuh, frame dibuang (`dropped`), supaya gambar selalu terbaru.
- Pi mengirim `hello` saat tersambung. XIAO membalas `status` + `camera state`, lalu Pi mengirim ulang preset aktif.
- Kamera dianggap offline bila tidak ada frame selama `camera.offline_timeout_s`.

## 4. Kontrak band: BLE

Nama iklan `GUIDEO-Band`. Orange Pi sebagai central (`bleak` di atas BlueZ).

| Service / characteristic | Isi |
|---|---|
| Heart Rate `180D` / `2A37`, notify 1 s | format standar: bpm + bit "sensor menempel". Tidak menempel → bpm 0 |
| Battery `180F` / `2A19`, notify | persen. **Opsional**: daftar komponen band belum memuat pembagi tegangan baterai |
| Device Information `180A` / `2A26` | versi firmware |
| Diagnostik `6e1d0002-5d1c-4f0a-9a53-47554944454f`, notify 1 s | `ir` (u32) untuk kalibrasi + RSSI (i8, 0 = tidak diketahui) |

- Pairing sekali dari aplikasi: menu Perangkat → Cari band (hanya HP pengelola). Vest yang mencari dan memasangkan, lalu menunggu satu
  kiriman detak sebagai bukti. Cadangan: `sbc/tools/pair_band.py`. Band yang sudah punya pasangan menolak perangkat lain; hapus pasangan
  dengan menahan tombol BOOT 5 detik. Pairing tanpa PIN, jadi lakukan di tempat aman, bukan di pameran.
- Alamat hasil pairing tersimpan di database dan mengalahkan `band.address`. Hanya alamat itu yang disambung, supaya band lain di pameran tidak terbaca.
- Pairing dengan enkripsi, karena datanya detak jantung anak.
- Putus → sambung ulang otomatis. Data > `heart_rate.stale_s` tidak dipakai.
- Hitungan "harus bertahan N detik" (`hr_high`/`hr_low`) **direset** bila jeda data > `heart_rate.max_gap_s` (5 s).
- MAX30102 di pergelangan lebih lemah dan mudah terganggu gerakan dibanding ujung jari. Ambang IR dan arus LED
  perlu dikalibrasi ulang di hardware.

## 5. Suara dan pin

`speaker.device: guardian` = device ALSA dari `deploy/setup_audio.sh NAMA_KARTU`: mencampur alarm dengan bicara langsung
(tanpa itu, yang kedua gagal "device busy") dan memberi kontrol volume yang tidak dimiliki MAX98357A. Kode pemutar, prioritas, suara kustom, dan bicara langsung tetap.

**Overlay I2S belum dibuat**, karena isinya tergantung kernel yang terpasang dan menebaknya berisiko. Jalankan
`bash deploy/check_i2s.sh` di Orange Pi (hanya membaca), lalu kirim hasilnya.

| MAX98357A | Pin header (rencana, **VERIFIKASI**) |
|---|---|
| VIN / GND | 5 V / GND |
| BCLK | 12 (PI1) |
| LRC | 35 (PI2), bekas LED hijau |
| DIN | 40 (PI3) |

**Risiko terbesar proyek ini:** beberapa pengguna melaporkan kartu suara I2S tidak muncul di Orange Pi Zero 2W,
termasuk dengan MAX98357A. Uji ini dulu sebelum mencetak casing. Overlay I2S juga bisa ikut mengambil PI0 (pin 29)
yang dipakai tombol panic; bila begitu, tombol pindah ke pin 32 (PI11, line 267).
Cadangan: sound card USB + PAM8403 (sudah ada di `WIRING.md`), cukup mengganti `speaker.device`.

## 6. Jaringan

- Skrip: `deploy/setup_ap.sh`; setelah terbukti jalan, `setup_ap.sh --matikan-wifi-internal`; `--hapus` membatalkan.
- **Modem harus muncul sebagai jaringan USB** di Orange Pi. Dulu Orange Pi memakai Wi-Fi modem (`SAFE`); skrip menolak
  mematikan Wi-Fi internal selama internet masih lewat situ.
- AP dibuat lewat NetworkManager (`ipv4.method shared`), yang sekaligus memberi IP dan meneruskan internet modem (NAT).
  Butuh paket `dnsmasq`.
- SSID `GUIDEO`, 5 GHz, WPA2. Password tidak disimpan di git. IP Orange Pi `192.168.60.1/24`, supaya tidak bentrok
  dengan modem `192.168.100.0/24`.
- Lokal: `ssh teen@192.168.60.1`, web `http://192.168.60.1:8000` atau `http://guardian.local:8000`. Tetap jalan walau 4G mati.
- **Satu alamat (`deploy/setup_https.sh`, belum diuji di perangkat):** `https://guardian.tail872fdf.ts.net` dipakai di
  mana saja. Di hotspot, DNS menjawab nama itu dengan `192.168.60.1` dan guardian melayani HTTPS di port 443 dengan
  sertifikat `tailscale cert` (`guardian/api/tls.py`), jadi bicara langsung jalan walau 4G mati. Di luar hotspot nama yang
  sama lewat Funnel. Pemberitahuan HP (Web Push) tetap butuh internet.
  - Sertifikat diperiksa tiap hari dan diperpanjang bila sisa < 30 hari; ±60 hari tanpa internet sama sekali masih aman.
  - Android "DNS pribadi" harus Otomatis/Nonaktif. Bila 4G vest mati, HP bisa memilih data selulernya sendiri: pilih
    "tetap tersambung" pada Wi-Fi GUIDEO atau matikan data seluler.
- **Aplikasi Android (`android/`, belum diuji di HP):** jalur lokal langsung ke gateway Wi-Fi tanpa DNS, dipastikan lewat
  sertifikat di atas, jadi tidak terpengaruh "DNS pribadi". Alarm latar belakang lewat `/ws/alarm?after=<seq>`, tanpa
  Firebase: alarm yang terlewat dan belum ditangani dikirim ulang saat HP tersambung lagi. `seq` = nomor urut kejadian, bukan jam,
  karena jam vest mundur setelah mati listrik. `seq` vest lebih kecil daripada milik HP = database baru, mulai lagi dari 0.
- Perangkat yang tersambung ikut memakai kuota 4G.
- **Belum pasti:** driver Linux komunitas untuk Tenda U11 (AIC8800D80) ada, tetapi mode AP-nya belum terbukti.
  Cadangan: AP dari Wi-Fi internal, dengan risiko mengganggu BLE karena antenanya sama.

![Arsitektur ringkas GUIDEO](diagram/arsitektur-ringkas.png)

Sambungan antarperangkat:

![Arsitektur GUIDEO](diagram/arsitektur.png)

Semua komponen dan proses, dari sensor sampai HP orang tua:

![Arsitektur lengkap GUIDEO](diagram/arsitektur-lengkap.png)

Gambar di `docs/diagram/` (HTML, SVG, PNG). Bila kontraknya berubah, gambarnya ikut diperbarui.

## 7. Aplikasi
### 7.1 Perangkat dan peran
Setiap HP login sendiri dengan nama dan bisa dicabut di menu **Perangkat** (`guardian/devices.py`).
| | Pengelola | Pemantau | HP anak |
|---|---|---|---|
| Masuk dengan | password dashboard | kode undangan | password pengelola, sekali |
| Melihat, menerima alarm, menjawab panggilan | ya | ya | tidak |
| Mengubah pengaturan, mencabut HP, pairing | ya | tidak | tidak |
| Membantu YOLO (hanya lewat APK di hotspot) | ya | ya | ya, didahulukan |

Mencabut HP pengelola tidak mengganti password: bila HP itu hilang, ganti juga `WEB_PASSWORD_HASH`.

### 7.2 Panggilan darurat (`guardian/emergency.py`, `api/call.py`)
![Alur panggilan darurat](diagram/panggilan-darurat.png)

- Darurat = keadaan yang menyala sampai dimatikan. HP anak: tahan 2 detik untuk menyalakan dan mematikan. Tombol vest: tahan 0,5 detik
  (`panic.confirm_ms`) untuk menyalakan, 2 detik untuk mematikan, dan **hanya mematikan panggilan yang dinyalakan tombol itu sendiri**.
- Setiap tekanan saat panggilan mati, atau saat panggilan dibuka oleh suara, menjadi kejadian baru: Telegram, notifikasi, dan lokasi baru.
- Penjawab pergi tanpa menandai aman → setelah 10 detik (`emergency.reanswer_s`) semua HP orang tua berdering dan suara anak direkam lagi.
  `ring` di pesan `call` naik setiap kali, supaya HP yang tadi didiamkan ikut berbunyi. Dashboard mengirim `{"do":"ping"}` tiap 3 detik di
  `/ws/call`; diam 15 detik = penjawab dianggap hilang.
- HP anak menulis keadaan sebenarnya: `answered_by` hanya terisi selama penjawabnya masih tersambung, dan `why` membedakan "ditandai aman"
  (`ack`) dari "tidak ada yang menjawab" (`timeout`, `emergency.max_s`).
- Vest atau aplikasi HP anak yang mati di tengah panggilan melanjutkan panggilan yang sama setelah hidup lagi.
- Sirene berbunyi di HP orang tua sampai dijawab; **vest diam** kecuali ada aturan Otomasi yang membunyikannya. Selama vest berbunyi,
  mikrofonnya hening.
- Suara lewat vest: HP anak dua arah, tombol vest bergantian. Yang pertama menjawab yang berbicara, HP lain ikut mendengar.
- `/ws/child/call` (HP anak) dan `/ws/call` (orang tua): suara µ-law 16 kHz mono, biner; keadaan dikirim sebagai JSON.
- Vest merekam sejak tombol ditekan (`emergency.record_max_s`). Tidak dijawab → rekaman tersimpan otomatis di HP orang tua.

### 7.2b Gangguan dan akses
- Event `fault`: tombol, deteksi senjata, mikrofon, ffmpeg, atau pembaca baterai tidak bekerja selama 2 menit. Event `child_battery`:
  baterai HP anak di bawah 15%.
- Program vest yang macet dihidupkan ulang systemd (`WatchdogSec`). Database yang rusak disisihkan (`guardian.db.rusak-<waktu>`) dan dibuat baru;
  pengaturan, zona, dan login HP diselamatkan bila masih terbaca.
- `faults` di status berisi bagian yang rusak beserta kalimatnya untuk orang tua (`engine/rules.py`). Halaman Detail menaruhnya paling atas.
- "Tandai semua ditangani" (`/api/events/ack_all`) melewati panggilan darurat yang masih berjalan dan menjawab `call_kept: true`.
  Panggilan hanya ditutup lewat **Tandai aman** atau dari yang menyalakannya.
- Ambang yang terbalik (misalnya detak rendah di atas detak tinggi) dan nomor telepon yang bukan nomor ditolak; kolomnya ditandai merah.
- Selama vest offline dashboard tidak mengirim perubahan sama sekali, jadi "belum tersimpan" berarti pasti belum. Vest menjawab 503 untuk
  bagian yang tidak siap (speaker, Telegram); 502 hanya berarti vest tidak terjangkau.
- Percobaan login dibatasi, kiriman besar tanpa login ditolak, dan tanpa `WEB_PASSWORD_HASH` tidak ada yang bisa masuk.

### 7.3 YOLO dibantu HP (`vision/assist.py`, `/ws/assist`)
![Perpindahan YOLO antara vest dan HP](diagram/perpindahan-yolo.png)

```
VEST PENUH --ada HP siap di hotspot--> UJI COBA --5 hasil bagus--> HP MEMBANTU (HP 2, 3, atau 5 fps, vest 0,5 fps)
    ^------------------- ada masalah ------------------------------------'
```
- Semua HP yang memakai APK boleh membantu, tetapi **hanya satu yang dipakai**: HP pilihan pengelola, lalu HP anak, lalu yang lebih dulu
  tersambung. HP yang dipakai berhenti atau gagal → HP berikutnya diuji, vest bekerja penuh selama itu.
- Pengaturan per HP di menu Perangkat, disimpan di vest dan hanya diubah pengelola (`/api/assist`, kontrak di `api/assist.py`):

| Pengaturan | Pilihan | Bawaan HP orang tua | Bawaan HP anak |
|---|---|---|---|
| Boleh membantu | ya/tidak | ya | ya |
| Kinerja | Hemat (2 fps, 1 thread), Seimbang (3, 2), Cepat (5, 4) | Seimbang | Seimbang |
| Kapan | aplikasi terbuka, juga layar mati, hanya saat dicas | aplikasi terbuka | juga layar mati |
| Batas baterai (tanpa dicas) | 20–80 % | 20 % | 50 %, sisanya untuk panggilan darurat |
| Batas suhu baterai | 35–45 °C | 43 °C | 43 °C |

- Ambang keyakinan dan jenis benda sengaja bukan pengaturan HP: hasilnya harus sama dengan detektor vest.
- HP anak berhenti membantu selama panggilan darurat menyala. HP di latar belakang mengetahui pengaturannya lewat `/ws/alarm` (tipe `yolo`)
  atau balasan `/api/child/location`.
- HP mengunduh model vest (`GET /api/model`, dikenali dari hash), menerima JPEG, dan membalas kotak deteksi. Filter temporal dan alarm tetap
  di vest.
- Kembali ke vest penuh: langsung saat salah satu batas di atas terlewati, aplikasi ditutup, atau HP panas menurut Android; paling lama ±3 s saat HP hilang atau terus
  terlambat; langsung saat vest melihat benda yang tidak dilaporkan HP (diuji lagi setelah 60 s).
- Tidak dipakai lewat internet (kuota 4G), saat preset kamera memakai pengolahan gambar yang tidak ditiru HP, atau saat HP terlalu lambat
  (tidak lulus uji dalam 20 s; dicoba lagi setelah 10 menit).

### 7.4 Stream kamera
Halaman Tuning Kamera, kartu Stream kamera: resolusi (160×120 sampai 800×600, bawaan 320×240) dan fps (1–25, bawaan 15). Ikut tersimpan
dalam preset. YOLO selalu memakai 320×256, jadi resolusi lebih besar hanya untuk tampilan dan foto. Saat CPU panas, preview tetap turun sampai
`api.stream_hot_fps`. Resolusi besar dengan fps tinggi bisa melebihi kemampuan USB XIAO; tandanya `dropped` terus bertambah. **Batasnya belum diukur.**

### 7.5 Perubahan dari sistem kacamata

- Status `glasses` dipecah menjadi `camera` dan `band`.
- Event baru `camera_offline` dan `band_offline`. Label `glasses_offline` tetap ada supaya riwayat lama terbaca,
  dan aturan otomasi lama yang memakainya otomatis menjadi dua aturan, `camera_offline` dan `band_offline`, karena dulu
  kacamata membawa kamera dan sensor detak sekaligus.
- Sensor otomasi baterai/sinyal kacamata diganti baterai dan sinyal band. Blok LED dihapus.
- Teks "kacamata" di dashboard, Telegram, dan notifikasi diganti kamera, band, atau vest.

## 8. Urutan kerja

| # | Pekerjaan | Status |
|---|---|---|
| 1 | Rencana + kontrak (dokumen ini) | **Selesai**, disetujui 01-01-2027 |
| 2 | Data detak dan deteksi basi tidak dipakai lagi; foto panic > 10 s tidak dilampirkan | **Selesai**, unit test |
| 3 | Penerima kamera USB (`guardian/ingest/`) + simulator | **Selesai**, diuji dengan simulator |
| 4 | Penerima band BLE (`guardian/sensors/band.py`) + simulator | **Selesai**, diuji dengan simulator. BLE asli belum |
| 5 | Firmware kamera (`kamera esp32s3/`, fw 3.0.0) | Build berhasil, belum di-upload; protokol diuji silang dengan Python |
| 6 | Firmware band (`band esp32c3/`, fw 1.0.0) | Build berhasil, belum di-upload |
| 7 | Event, otomasi, dashboard; LED, HW-BT, MQTT dihapus | **Selesai**, unit test + Chromium |
| 8 | Skrip AP, audio, udev | Ditulis, belum pernah dijalankan di Orange Pi. Overlay I2S belum (bagian 5) |
| 9 | Mikrofon, deteksi teriakan, lokasi HP anak ([rancangan](RANCANGAN_HP_ANAK_DAN_SUARA.md), fw kamera 3.1.0) | Kode jadi, diuji dengan simulator |
| 10 | Aplikasi 1.0.3: offline penuh, login per HP, panggilan darurat, pairing band, YOLO dibantu HP (bagian 7) | Kode jadi, diuji dengan simulator |
| 11 | Aplikasi 1.0.4 dan fw kamera 3.2.0: YOLO di semua HP dengan pengaturan, stream kamera dari aplikasi (7.3, 7.4) | Kode jadi, diuji dengan simulator |
| 12 | Perbaikan hasil pemeriksaan menyeluruh, aplikasi 1.0.5 (7.2, 7.2b) | Kode jadi, diuji dengan simulator |
| 13 | Perbaikan 13 temuan uji web dan tampilan halaman sementara, aplikasi 1.0.6 (7.2b) | Kode jadi, diuji dengan simulator |
| 14 | Uji hardware | Menunggu hardware |
| 15 | Deteksi perkelahian dan rekaman "tolong" ([rancangan](RANCANGAN_PERKELAHIAN_DAN_TOLONG.md), branch `fitur-perkelahian`) | Kode vest, dashboard, dan alatnya ada (02-01-2027), bawaan mati. Model belum dilatih, belum diuji di perangkat |

## 9. Urutan uji hardware
Perintah lengkapnya di [PASANG.md](PASANG.md).

1. `bash deploy/setup_arch.sh` (juga mematikan Mosquitto lama dan memasang izin batas CPU), reboot.
2. `bash deploy/check_i2s.sh`. Ini risiko terbesar, jadi dahulukan. Setelah kartu suara muncul: `setup_audio.sh`, `tools/check_speaker.py`.
3. Upload firmware kamera, colok ke hub, cek `/dev/guardian-cam`, fps dan "frame kamera dibuang" di Detail Perangkat (Angka teknis).
4. Upload firmware band, pasangkan dari aplikasi (menu Perangkat), kalibrasi IR di pergelangan.
5. `setup_ap.sh`, uji internet dari HP di hotspot, baru `--matikan-wifi-internal`. Lalu `setup_https.sh`, dan uji bicara langsung dengan 4G dimatikan.
6. Mikrofon dan HP anak: daftar uji di [TODO.md](TODO.md) bagian E. Aplikasi 1.0.6: bagian H.
7. Cabut-colok kamera, matikan band, tekan panic, lalu uji 1 jam.

Kembali ke sistem lama: pakai branch `final` dan jalankan ulang `deploy/setup_arch.sh` miliknya (memasang Mosquitto lagi).
