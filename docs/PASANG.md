# Memasang GUIDEO dari awal

Urutan lengkap dari Orange Pi kosong sampai HP menerima alarm. Dibuat 01-01-2027, **belum pernah dijalankan di perangkat**:
bila satu langkah gagal, berhenti di situ dan catat keluarannya. Alasan tiap pilihan ada di [SMART_VEST.md](SMART_VEST.md),
daftar uji sesudahnya di [TODO.md](TODO.md) bagian H.

Perbarui **vest, firmware kamera, dan semua HP bersamaan**. Versi yang tidak sama membuat alarm atau panggilan gagal.

## 0. Sebelum dinyalakan
- Kabel sesuai [WIRING.md](WIRING.md). Sel baterai memakai papan proteksi atau sekring.
- INA219 dipasang di **sisi baterai**. Shunt bawaan 0,1 Ω membuat persen baterai terbaca terlalu rendah saat beban besar dan hanya
  mengukur sampai 3,2 A. Ganti dengan ±0,01 Ω, lalu isi `power.shunt_ohm: 0.01` **dan** `power.max_current_a: 8`.
- Baterai 3000 mAh: pastikan sel dan papan proteksinya kuat ±5,5 A (perkiraan saat regulator 5 V 3 A terbebani penuh).
- Tombol panic jenis **NO**: dengan multimeter, kedua kakinya tidak tersambung saat dilepas dan tersambung saat ditekan.
  Bila terbalik, ubah `panic.button_type` menjadi `nc`; kalau tidak, darurat menyala saat tombol dilepas.
- Overlay I2C dan UART: [WIRING.md](WIRING.md) bagian Overlay.

## 1. Program vest (Orange Pi, lewat SSH)
```bash
git clone -b smart-vest https://github.com/Abedtegar/Pocket.git ~/guardian
cd ~/guardian/sbc
bash deploy/setup_arch.sh                  # tanpa sudo di depannya. Debian: deploy/setup_pi.sh
.venv/bin/python tools/hash_password.py    # password dashboard, minimal 10 karakter
nano .env                                  # tempel hasilnya, isi TELEGRAM_TOKEN dan TELEGRAM_CHAT_ID
sudo reboot
```
- **Password wajib diisi.** Tanpa `WEB_PASSWORD_HASH`, vest menolak semua login karena halamannya terbuka di internet.
- Masih memakai folder dari `final`? `git status` dulu untuk mencatat `config.yaml` yang pernah Anda ubah, lalu
  `git fetch origin && git switch smart-vest && git pull`, dan jalankan `setup_arch.sh` lagi.
- Periksa: `ffmpeg -version` menampilkan versi, dan `.venv/bin/pytest -q` lulus semua.

## 2. Suara
```bash
bash deploy/check_i2s.sh                   # kartu suara MAX98357A muncul?
bash deploy/setup_audio.sh NAMA_KARTU      # nama di dalam [ ] dari /proc/asound/cards
.venv/bin/python tools/check_speaker.py
```
Overlay I2S belum dibuat. Kalau kartunya belum muncul, kirim keluaran `check_i2s.sh` dulu; langkah lain tetap bisa dilanjutkan.

## 3. Firmware (laptop, PlatformIO)
```bash
cd "kamera esp32s3" && pio run -t upload   # lalu colok XIAO ke hub Orange Pi: ls -l /dev/guardian-cam
cd "../band esp32c3" && pio run -t upload
```

## 4. Nyalakan
```bash
sudo systemctl enable --now guardian
journalctl -u guardian -f
```
Buka `http://IP-ORANGE-PI:8000`, masuk, lalu lihat Detail Perangkat. Bagian yang belum terpasang: `enabled: false` di `config.yaml`,
kalau tidak vest mengabarkan gangguan.

## 5. Hotspot dan HTTPS
Tailscale harus sudah masuk (`tailscale status`). Di Orange Pi baru: pasang Tailscale, lalu `sudo tailscale up`, dan aktifkan HTTPS
Certificates serta Funnel di halaman admin Tailscale.
```bash
bash deploy/setup_ap.sh                         # Tenda U11 menjadi hotspot GUIDEO
bash deploy/setup_ap.sh --matikan-wifi-internal # setelah HP di hotspot mendapat internet
sudo tailscale funnel --bg 8000                 # alamat dari internet
bash deploy/setup_https.sh                      # alamat yang sama di hotspot; perlu internet sekali
```

## 6. HP
1. Pasang APK di semua HP ([android/README.md](../android/README.md)). HP orang tua masuk dengan password (pengelola) atau kode undangan (pemantau).
2. HP anak: menu ☰ → Pairing ke vest. Isi nomor orang tua.
3. Band: HP pengelola → menu Perangkat → Cari band → Pasangkan. Lakukan di rumah, karena pairing tanpa PIN.
4. Coba sekali: tahan tombol darurat di HP anak, jawab dari HP orang tua, lalu **Tandai aman**.

## Memperbarui
```bash
cd ~/guardian && git pull && cd sbc && bash deploy/setup_arch.sh && sudo systemctl restart guardian
```
`setup_arch.sh` perlu dijalankan lagi karena berkas systemd ikut berubah. Rekaman suara, `.env`, dan data tidak ditimpa.
