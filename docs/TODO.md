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
- [ ] D3. Deteksi dibantu HP selama aplikasi terbuka di jaringan lokal. Vest tetap mendeteksi sendiri.

## E. Lokasi HP anak dan deteksi suara
Rancangan: [RANCANGAN_HP_ANAK_DAN_SUARA.md](RANCANGAN_HP_ANAK_DAN_SUARA.md). **Belum diuji di perangkat.**
- [x] E1. Mikrofon XIAO: dengar langsung dan rekaman alarm (firmware 3.1.0).
- [x] E2. Deteksi teriakan dan tangisan. Di tempat ramai masih sering terlewat (hasil ukur di rancangan 4.4).
- [x] E3. Peran HP anak, lokasi dari HP, kode BLE, tombol darurat.
- [ ] E4. Deteksi "tolong": alat rekam dan skrip latih jadi, **menunggu rekaman ±30 orang** (`model/suara/README.md`).

Urutan uji di perangkat:
1. `.venv/bin/python tools/make_sounds.py listen.wav` (bunyi pembuka dengar langsung), upload firmware kamera 3.1.0.
2. Detail Perangkat → kartu Mikrofon: naik saat bertepuk tangan, `mic_dropped` tidak terus bertambah, fps video tidak turun.
3. Dengar langsung, lalu teriak dari pemakai vest di kelas dan di tempat ramai. Catat yang terdeteksi dan alarm palsu per jam.
4. Pasangkan HP anak. Lihat "Di dekat vest" dengan Bluetooth saja (di luar hotspot), dan band tidak ikut terputus.
5. Kunci HP anak 2 jam, periksa jeda laporan di dashboard. Coba tombol darurat dari dekat dan dari jauh.

## F. Aplikasi: beranda saat offline dan menu Pairing
Keputusan user 01-01-2027, **belum ada kode** (menunggu persetujuan mulai).
- [ ] F1. Beranda tiap peran langsung tampil walau vest mati. File dashboard ikut di APK, diganti versi dari vest bila tersambung.
- [ ] F2. Titik hijau/merah di atas = HP tersambung ke vest atau tidak; diketuk → sebabnya. Fitur yang butuh vest abu-abu saat merah.
- [ ] F2b. HP orang tua, offline: **semua halaman tetap bisa dibuka**, hanya datanya kosong. Simpan, bicara, dan dengar → pesan "Vest
  offline, belum tersimpan" (tidak diantre di HP). Belum pernah login → password baru diminta saat vest tersambung.
- [ ] F3. HP orang tua, offline: lokasi dan riwayat **terakhir** beserta jamnya. Disimpan di HP, hanya bila sudah login, dihapus saat keluar.
- [ ] F4. Pilihan jaringan (Otomatis/Lokal/Internet) pindah ke sidebar dan titik status; bilah biru dihapus. HP anak: **otomatis saja**.
- [ ] F5. Menu Pairing di sidebar. HP orang tua: vest, peran HP, HP anak, dan **band**. HP anak: hanya memasangkan HP itu ke vest.
- [ ] F6. Vest: cari dan pasangkan band dari aplikasi (pengganti `tools/pair_band.py` + mengisi `band.address`). Perlu band asli untuk diuji.
- [ ] F7. HP anak: tombol darurat tampil abu-abu "belum dipasangkan" sebelum pairing.

## G. Panggilan suara darurat dan daftar perangkat
Keputusan user 01-01-2027, **belum ada kode** (menunggu persetujuan mulai).
- [ ] G1. Darurat = keadaan yang menyala sampai dimatikan. HP anak: tahan 2 s menyalakan, tahan 2 s mematikan. Tombol fisik vest sama.
  Dimatikan dari sisi anak → mikrofon berhenti, alarm di HP orang tua tetap sampai ditandai aman.
- [ ] G2. **Sirene di HP orang tua** sampai dijawab, juga saat dashboard sedang terbuka. **Vest diam** secara bawaan untuk `panic`,
  `help_call`, `distress`; bunyi di vest hanya lewat aturan Otomasi. Aturan yang sudah tersimpan tidak diubah.
- [ ] G3. Suara mengikuti tombol: HP anak → mikrofon HP anak (dua arah), tombol vest → mikrofon vest (bergantian). Lewat vest.
  Orang tua menekan **Jawab** dulu. Yang pertama menjawab yang berbicara, HP lain bisa ikut mendengar.
- [ ] G4. Vest merekam sejak tombol ditekan; bila tidak dijawab, rekaman disimpan otomatis di HP orang tua (menyusul bila HP itu mati).
- [ ] G5. Vest tidak terjangkau → tombol besar "Telepon orang tua" di HP anak. Nomor diisi saat pairing.
- [ ] G6. Menu **Perangkat** (menggantikan Pairing di F5): HP yang memantau, HP anak, perangkat vest. Login per HP dengan nama,
  bisa dicabut satu per satu. Dua tingkat: **pengelola** dan **pemantau** (melihat, menerima alarm, menjawab). Semua HP login ulang sekali.
