# TODO smart vest

Diperbarui 01-01-2027. B, C1–C4, dan D1 sudah ditulis dan lulus test di komputer; **belum ada yang diuji di Orange Pi**.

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
Rancangan: [RANCANGAN_HP_ANAK_DAN_SUARA.md](RANCANGAN_HP_ANAK_DAN_SUARA.md). Belum ada kode.
- [ ] E1. Mikrofon XIAO: dengar langsung dan rekaman alarm.
- [ ] E2. Deteksi teriakan dan tangisan.
- [ ] E3. Peran HP anak, lokasi dari HP, kode BLE.
- [ ] E4. Deteksi "tolong".
