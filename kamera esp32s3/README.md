# Firmware kamera vest (XIAO ESP32S3 Sense)

Mengirim JPEG dan status ke Orange Pi lewat kabel USB, dan menerima parameter sensor. Tanpa Wi-Fi dan Bluetooth.
Format paket: `../docs/SMART_VEST.md` bagian 3.

| File | Isi |
|---|---|
| `include/packet.h` | susunan paket + CRC, sama dengan `../sbc/guardian/ingest/usb_protocol.py` (diuji silang) |
| `include/config.h` | ukuran buffer, tenggat |
| `src/camera.*` | kamera + task frame (core 1). Kamera gagal → dicoba lagi tiap 5 detik |
| `src/camera_tuning.*` | parameter sensor, validasi rentang, simpan NVS |
| `src/usb_link.*` | kirim/terima paket, status tiap 2 detik, log (core 0) |

## Build dan upload
```bash
pio run
pio run -t upload     # di laptop. Bila XIAO tersambung ke Orange Pi: hentikan guardian dulu
```
Keluaran serial berupa paket biner, jadi `pio device monitor` tidak terbaca. Lognya muncul di `journalctl -u guardian`
dengan awalan `kamera:`. Upload gagal → tahan BOOT, tekan RESET, lepas BOOT.

## Parameter sensor
`framesize` (QQVGA/QVGA/CIF/VGA/SVGA), `fps` 1–25 (laju kirim, bawaan 15), `quality` 4–63, `brightness/contrast/saturation/sharpness` −2..2, `awb` 0/1,
`wb_mode` 0–4, `aec` 0/1, `aec_value` 0–1200, `ae_level` −2..2, `agc` 0/1, `agc_gain` 0–30, `gainceiling` 0–6,
`hmirror/vflip/lenc/bpc/wpc/raw_gma/dcw` 0/1. Nilai di luar rentang ditolak dan dicatat di `errors`.
