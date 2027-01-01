# TODO smart vest

Disimpan 01-01-2027. Belum ada yang dikerjakan. Angka bertanda ± adalah perkiraan, ukur di Orange Pi sebelum dan sesudah.

## A. Ukur dulu (di Orange Pi)
- [ ] Saat web lambat: `curl -s -o /dev/null -w '%{time_total}s\n' http://127.0.0.1:8000/`.
  Di atas ±0,5 s = CPU/program; cepat tetapi HP lambat = jaringan/internet.
- [ ] Batas CPU sementara (hilang setelah reboot), jalankan 15–20 menit, catat suhu dan fps:
  `cat /sys/devices/system/cpu/cpufreq/policy0/scaling_available_frequencies`, lalu
  `echo 1200000 | sudo tee /sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq`.

## B. Web tetap lancar
- [ ] B1. YOLO di proses sendiri: prioritas rendah, maksimal 2 core. Web, alarm, panic didahulukan; YOLO macet tidak
  mematikan web.
- [ ] B2. Leaflet dan Blockly disimpan di Orange Pi (sekarang dari `unpkg.com`, dan Leaflet menahan `app.js`).
- [ ] B3. Fps preview turun saat CPU panas (mis. 15 → 8).

## C. Mengurangi panas
- [ ] C1. Batas kecepatan CPU ±1,0–1,2 GHz, bisa diatur di `config.yaml`.
- [ ] C2. Input model 320×256 (ekspor ulang, tanpa training; ±20 % lebih ringan).
- [ ] C3. Fps adaptif: 1–1,5 saat aman, 3–4 saat ada kandidat. Risiko: benda sekilas bisa terlewat.
- [ ] C4. Rem termal bertahap, tidak langsung ke 1,5 fps.
- [ ] C5. Uji NCNN, bandingkan kecepatan dan hasil deteksinya dengan ONNX.
- [ ] C6. Opsional: INT8 (manfaat belum pasti di CPU ini), atau modul AI terpisah bila semua di atas kurang.

## D. Satu aplikasi untuk lokal dan internet (usulan, menunggu keputusan user)
Masalah saat pameran: suara butuh HTTPS (Tailscale), sedangkan yang lancar adalah HTTP lokal, jadi harus berpindah aplikasi.
- [ ] D1. HTTPS lokal: alamat Tailscale yang sama diarahkan langsung ke Orange Pi di hotspot, dengan sertifikat Tailscale.
- [ ] D2. APK Android.
- [ ] D3. Deteksi dibantu HP selama aplikasi terbuka di jaringan lokal. Vest tetap mendeteksi sendiri.
