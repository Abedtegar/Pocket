# Firmware band detak jantung (ESP32-C3 Super Mini + MAX30102)

Mengirim detak jantung ke Orange Pi lewat BLE. Format data: `../docs/SMART_VEST.md` bagian 4.

| MAX30102 | ESP32-C3 (VERIFIKASI) |
|---|---|
| SDA / SCL | GPIO5 / GPIO6 |
| VIN / GND | 3V3 / GND |

Baterai: `BATTERY_ENABLED 0` sampai pembagi tegangan 2×100k (BAT+ → GPIO3) terpasang.

## Build dan upload
```bash
pio run -t upload
pio device monitor    # log: alamat BLE, status sensor, pairing
```

## Pairing
1. Nyalakan band, lalu di aplikasi GUIDEO (HP pengelola): menu Perangkat → Cari band → Pasangkan. Selesai.
   Tanpa aplikasi, di Orange Pi: `.venv/bin/python tools/pair_band.py` untuk melihat alamatnya.
2. `.venv/bin/python tools/pair_band.py ALAMAT`, lalu isi `band.address` di `config.yaml`.

Setelah berpasangan, band menolak perangkat lain. Menghapus pasangan: tahan tombol BOOT 5 detik saat band menyala, lalu pasangkan lagi
dari aplikasi; kunci lama di vest dihapus sendiri. Pairing tidak memakai PIN, jadi lakukan di tempat aman.

## Kalibrasi
Lihat `ir` di Pengaturan → Diagnostik. Tidak dipakai: harus di bawah `HR_AMBANG_IR` (50000). Dipakai: jauh di atas ambang
tetapi di bawah 250000 (jenuh). Sinyal lemah → naikkan `HR_LED_ARUS`; jenuh → turunkan. Pergelangan tangan jauh lebih
lemah daripada ujung jari dan mudah terganggu gerakan, jadi bandingkan hasilnya dengan alat ukur lain.
