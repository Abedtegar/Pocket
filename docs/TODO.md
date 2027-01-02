# TODO smart vest

Diperbarui 01-01-2027. B, C1–C4, D1, D2, dan E1–E3 sudah ditulis dan lulus test di komputer; **belum ada yang diuji di Orange Pi**.

## A. Ukur di Orange Pi
- [ ] Jalankan ulang `bash deploy/setup_arch.sh` (unit systemd berubah), lalu `journalctl -u guardian | grep -E "batas kecepatan|proses vision"`.
- [ ] Suhu, MHz, dan fps di layar Detail Perangkat setelah 15–20 menit, untuk `system.cpu_max_mhz` 1008, 1200, 1296, dan
  `null`. Pilih yang suhunya stabil di bawah ±70 °C.
- [ ] Saat web lambat: `curl -s -o /dev/null -w '%{time_total}s\n' http://127.0.0.1:8000/`.
  Di atas ±0,5 s = CPU/program; cepat tetapi HP lambat = jaringan/internet.
- [ ] RAM: proses terpisah menambah ±20 MB (diukur di komputer, bukan Orange Pi). Bila RAM mepet: `vision.process: false`.
- [ ] Fps adaptif: gerakkan pisau/gunting melewati kamera dengan cepat. Terlalu sering lolos → naikkan
  `vision.adaptive.idle_fps` atau `enabled: false`.

## B. Web tetap lancar
- [x] B1. YOLO di proses sendiri (`vision/worker.py`): prioritas rendah, core 2–3, dinyalakan ulang bila mati/macet.
- [x] B2. Leaflet dan Blockly di `web/vendor/`. Hanya gambar peta yang butuh internet.
- [x] B3. Fps preview turun bertahap saat panas (15 → 8, `api.stream_hot_fps`).

## C. Mengurangi panas
- [x] C1. Batas kecepatan CPU (`system.cpu_max_mhz`, sekarang 1200).
- [x] C2. Input model 320×256 (`tools/make_rect_model.py`, tanpa training).
- [x] C3. Fps adaptif: 1,5 saat aman, `max_fps` (3) saat ada kandidat (`vision.adaptive`).
- [x] C4. Rem termal bertahap: penuh sampai 68 °C, 1 fps mulai 78 °C.
- [ ] C5. Uji NCNN, bandingkan kecepatan dan hasil deteksinya dengan ONNX.
- [ ] C6. Opsional: INT8 (manfaat belum pasti di CPU ini), atau modul AI terpisah bila semua di atas kurang.

## D. Satu aplikasi untuk lokal dan internet
- [x] D1. HTTPS lokal dengan alamat Tailscale yang sama (`deploy/setup_https.sh`). Butuh hotspot Tenda.
- [x] D2. APK Android (`android/`, tahap A dan B): dashboard, tombol jalur, mikrofon, alarm latar belakang. **Belum diuji di HP.**
- [x] D3. Deteksi dibantu HP di hotspot: pengelola, pemantau, atau HP anak, dengan pengaturan per HP (`vision/assist.py`, SMART_VEST.md
  bagian 7.3). Vest tetap mengawasi 0,5 fps dan memutuskan alarm. **Belum diukur di Orange Pi dan HP asli.**

## E. Lokasi HP anak dan deteksi suara
Rancangan: [RANCANGAN_HP_ANAK_DAN_SUARA.md](RANCANGAN_HP_ANAK_DAN_SUARA.md). **Belum diuji di perangkat.**
- [x] E1. Mikrofon XIAO: dengar langsung dan rekaman alarm (firmware 3.1.0).
- [x] E2. Deteksi teriakan dan tangisan. Di tempat ramai masih sering terlewat (hasil ukur di rancangan 4.4).
- [x] E3. Peran HP anak, lokasi dari HP, kode BLE, tombol darurat.
- [ ] E4. Deteksi "tolong": alat rekam dan skrip latih jadi, **menunggu rekaman**: percobaan 5–8 orang dulu, lalu
  ±30 orang (`model/suara/README.md`, [rancangan](RANCANGAN_PERKELAHIAN_DAN_TOLONG.md) bagian 8).

Urutan uji di perangkat:
1. Upload firmware kamera 3.2.0 (bunyi pembuka dengar langsung dibuat oleh `setup_arch.sh`).
2. Detail Perangkat → Angka teknis → Suara sekitar: naik saat bertepuk tangan, `mic_dropped` tidak terus bertambah, fps video tidak turun.
3. Dengar langsung, lalu teriak dari pemakai vest di kelas dan di tempat ramai. Catat yang terdeteksi dan alarm palsu per jam.
4. Pasangkan HP anak. Lihat "Di dekat vest" dengan Bluetooth saja (di luar hotspot), dan band tidak ikut terputus.
5. Kunci HP anak 2 jam, periksa jeda laporan di dashboard. Coba tombol darurat dari dekat dan dari jauh.

## F. Aplikasi: beranda saat offline dan menu Pairing
Keputusan user 01-01-2027. **Kode jadi, belum diuji di perangkat.**
- [x] F1. Beranda tiap peran langsung tampil walau vest mati. File dashboard ikut di APK, diganti versi dari vest bila tersambung.
- [x] F2. Titik hijau/merah di atas = HP tersambung ke vest atau tidak; diketuk → sebabnya. Semua halaman tetap bisa dibuka (F2b).
- [x] F2b. HP orang tua, offline: **semua halaman tetap bisa dibuka**, hanya datanya kosong. Simpan, bicara, dan dengar → pesan "Vest
  offline, belum tersimpan" (tidak diantre di HP). Belum pernah login → password baru diminta saat vest tersambung.
- [x] F3. HP orang tua, offline: lokasi dan riwayat **terakhir** beserta jamnya. Disimpan di HP, hanya bila sudah login, dihapus saat keluar.
- [x] F4. Pilihan jaringan (Otomatis/Lokal/Internet) pindah ke sidebar dan titik status; bilah biru dihapus. HP anak: **otomatis saja**.
- [x] F5. Menu Pairing di sidebar. HP orang tua: vest, peran HP, HP anak, dan **band**. HP anak: hanya memasangkan HP itu ke vest.
- [x] F6. Vest: cari dan pasangkan band dari aplikasi (pengganti `tools/pair_band.py` + mengisi `band.address`). Perlu band asli untuk diuji.
- [x] F7. HP anak: tombol darurat tampil abu-abu "belum dipasangkan" sebelum pairing.

## G. Panggilan suara darurat dan daftar perangkat
Keputusan user 01-01-2027. **Kode jadi, belum diuji di perangkat.**
- [x] G1. Darurat = keadaan yang menyala sampai dimatikan. HP anak: tahan 2 s menyalakan, tahan 2 s mematikan. Tombol fisik vest: tahan
  0,5 s menyalakan, 2 s mematikan, dan hanya panggilan yang dinyalakan tombol itu.
  Dimatikan dari sisi anak → mikrofon berhenti, alarm di HP orang tua tetap sampai ditandai aman.
- [x] G2. **Sirene di HP orang tua** sampai dijawab, juga saat dashboard sedang terbuka. **Vest diam** secara bawaan untuk `panic`,
  `help_call`, `distress`; bunyi di vest hanya lewat aturan Otomasi. Aturan yang sudah tersimpan tidak diubah.
- [x] G3. Suara mengikuti tombol: HP anak → mikrofon HP anak (dua arah), tombol vest → mikrofon vest (bergantian). Lewat vest.
  Orang tua menekan **Jawab** dulu. Yang pertama menjawab yang berbicara, HP lain bisa ikut mendengar.
- [x] G4. Vest merekam sejak tombol ditekan; bila tidak dijawab, rekaman disimpan otomatis di HP orang tua (menyusul bila HP itu mati).
- [x] G5. Vest tidak terjangkau → tombol besar "Telepon orang tua" di HP anak. Nomor diisi saat pairing.
- [x] G6. Menu **Perangkat** (menggantikan Pairing di F5): HP yang memantau, HP anak, perangkat vest. Login per HP dengan nama,
  bisa dicabut satu per satu. Dua tingkat: **pengelola** dan **pemantau** (melihat, menerima alarm, menjawab). Semua HP login ulang sekali.

## H. Urutan uji APK 1.0.6 di perangkat
Pemasangannya: [PASANG.md](PASANG.md).
Vest, firmware kamera (3.2.0), dan semua HP diperbarui **bersama**. Semua HP login ulang sekali; yang memakai password dashboard menjadi pengelola.
1. Tanpa vest: pilih "HP orang tua", buka semua halaman. Titik merah, tidak ada permintaan password.
   Buka Detail Perangkat setelah vest tersambung: bagian yang memang belum dipasang akan muncul di "Perlu diperiksa". Yang tidak dipakai
   dimatikan di `config.yaml` (`enabled: false`).
2. Dengan vest: login, titik hijau. Menu Perangkat → undang pemantau dengan kode di HP kedua, lalu cabut.
3. HP anak: pasangkan, tahan tombol darurat 2 s. HP orang tua berbunyi sirene walau terkunci, Jawab, bicara dua arah. Dengarkan gema:
   coba berjauhan dan berdekatan. Tahan 2 s lagi untuk mematikan.
4. Jangan dijawab 1 menit, matikan dari HP anak: rekaman muncul di HP orang tua.
5. Tombol vest: sirene di HP, suara dari mikrofon vest, tahan untuk bicara ke speaker vest. Vest sendiri harus diam.
   Bila vest berbunyi, ada aturan Otomasi tersimpan yang membunyikannya.
   Ukur dulu tombolnya dengan multimeter: NO = tidak tersambung saat dilepas.
   a. Jawab, lalu matikan Wi-Fi dan data HP penjawab: setelah ±25 detik semua HP orang tua berbunyi lagi, dan HP anak tidak lagi menulis
      "mendengarmu". Nyalakan lagi: HP penjawab tersambung sendiri.
   b. Jawab, lalu Tutup telepon: HP berbunyi lagi setelah 10 detik sampai ditandai aman.
   c. Saat panggilan masih berjalan, Diamkan lalu Riwayat → Tandai semua ditangani: panggilannya harus tetap berjalan.
   d. Pengaturan → Simulasikan kejadian → "Teriakan + tanda bahaya", lalu tekan tombol vest: harus ada Telegram kedua dengan lokasi baru.
   e. Di tengah panggilan, geser aplikasi HP anak dari daftar aplikasi: suaranya tersambung lagi dalam ±15 detik. Bila muncul notifikasi
      "Ketuk supaya suaramu terdengar", ketuk, lalu pastikan suaranya kembali. Perilakunya berbeda tiap merek HP.
6. Matikan vest: HP anak menampilkan "Telepon orang tua". Dashboard menjadi merah dalam ±8 detik. Hidupkan lagi, alarm yang terlewat menyusul.
7. Band: menu Perangkat → Cari band → Pasangkan. Restart guardian, band tersambung sendiri.
8. YOLO: buka aplikasi di hotspot, Detail Perangkat menampilkan Deteksi "oleh HP ...". Catat ms, suhu vest, dan suhu HP 15 menit dengan dan tanpa
   bantuan HP. Tunjukkan gunting, lalu matikan layar HP: deteksi harus lanjut di vest.
9. YOLO di HP anak: sambungkan HP anak ke hotspot GUIDEO, kunci layarnya. Menu Perangkat harus menampilkan "sedang mendeteksi untuk vest".
   Catat **persen baterai per jam** dan suhu HP dengan dan tanpa bantuan, lalu putuskan batas baterai dan kinerjanya.
   Bila HP sering "terputus" saat layar mati, Wi-Fi HP tertidur: catat merek HP-nya (WifiLock belum dipakai).
10. Pindahkan HP yang membantu secara manual, lalu matikan HP itu: HP lain atau vest harus menggantikan paling lama ±3 detik.
11. Stream kamera: naikkan fps lalu resolusi satu per satu. Catat kombinasi tertinggi yang `dropped`-nya tidak terus bertambah, dan suhu vest.

## I. Deteksi perkelahian (branch `fitur-perkelahian`)
Rancangan: [RANCANGAN_PERKELAHIAN_DAN_TOLONG.md](RANCANGAN_PERKELAHIAN_DAN_TOLONG.md). Kode vest, dashboard, dan alatnya sudah ada; **modelnya belum dilatih**.
- [x] P1a. MoViNet-A0-Stream ke ONNX dan alat ukur `tools/bench_fight.py`.
- [ ] P1. Jalankan alat ukurnya di Orange Pi, ±40 menit: langkah di [model/perkelahian/README.md](../model/perkelahian/README.md).
- [ ] P1b. Rekam 2–3 orang dewasa lewat kamera vest: gerakannya terlihat jelas atau tidak? Langkah: [PANDUAN_REKAM_PERKELAHIAN.md](PANDUAN_REKAM_PERKELAHIAN.md).
- [ ] P2. Rekam percobaan "tolong" 5–8 orang.
- [ ] P3. Rekam adegan peran dengan izin (alat: `tools/record_fight.py`). Cek lisensi data publik di halaman resminya: `model/perkelahian/DATA_PUBLIK.md`.
- [ ] P4. Latih MoViNet dan YOLO pembanding, bandingkan pada data uji yang sama. Skripnya sudah ada; `latih_yolo.py latih` belum pernah dijalankan.
- [x] P5. Vest dan dashboard (baru diuji dengan model tiruan dan simulator): event `fight`, gabungan tanda, klip, sakelar. Alarmnya (`distress`) ikut membuka panggilan darurat dengan sirene (keputusan user).
- [ ] P6. APK: mode HP dan Gabungan.
- [ ] P7. Uji di vest: ≥ 70% adegan terdeteksi, ≤ 1 catatan salah per jam, ≤ 1 sirene palsu per hari.
