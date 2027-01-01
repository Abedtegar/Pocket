#pragma once
// Konstanta firmware band. Nilai bertanda KALIBRASI ditentukan di hardware.

#define FW_VERSION "1.0.0"

// ---------------------------------------------------------------- BLE
#define BLE_NAME "GUIDEO-Band"       // sama dengan NAME di sbc/guardian/sensors/band.py
#define BLE_TX_DBM 9                 // tubuh menyerap 2,4 GHz; turunkan bila baterai lebih penting
#define NOTIFY_MS 1000
#define ENCRYPT_TIMEOUT_MS 15000     // penyambung yang tidak terenkripsi sampai batas ini diputus
#define BOND_RESET_MS 5000           // tahan tombol BOOT selama ini -> pasangan dihapus
#define PIN_BOOT 9

// --------------------------------------------------- MAX30102 (VERIFIKASI pin)
// GPIO8/9 dihindari: dipakai LED papan, tombol BOOT, dan penentu mode boot.
#define HR_SDA_PIN 5
#define HR_SCL_PIN 6
#define HR_AMBANG_IR 50000L          // di bawah ini = tidak menempel. KALIBRASI di pergelangan
#define HR_LED_ARUS 0x3F             // arus LED IR (0x1F cukup di ujung jari). KALIBRASI
#define HR_SAMPLE_AVG 4              // 400 Hz / 4 = 100 sampel per detik
#define HR_JENDELA 7                 // median dari 7 detak terakhir (ganjil, 3-15)
#define HR_BPM_VALID_MIN 30
#define HR_BPM_VALID_MAX 220
#define HR_TOLAK_GANDA 1             // buang interval ~2x median (denyut terlewat)
#define HR_TANPA_DENYUT_MS 5000      // tanpa denyut selama ini -> bpm 0, bukan angka lama
#define HR_RETRY_MS 5000             // sensor tidak terdeteksi -> coba lagi

// ---------------------------------------------------------------- baterai
// Perlu pembagi tegangan 2x100k dari BAT+ ke pin ADC. 0 = belum dipasang, persentase tidak dikirim.
#define BATTERY_ENABLED 0
#define BATTERY_PIN 3
#define BATTERY_MS 30000
