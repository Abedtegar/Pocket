#pragma once
#include <Arduino.h>

// Hemat daya saat tidak ada WiFi (mis. dicas di rumah, modem mati). Lihat SLEEP_* di config.h.
namespace power_save {

// Panggil paling awal di setup(). Bila bangun dari timer deep sleep: pindai SSID;
// SSID tidak terlihat -> langsung tidur lagi (kamera/HR tidak diinit); terlihat -> kembali, boot normal.
void checkWake();

// Lepas semua kunci pad GPIO (dipanggil checkWake; juga dipakai firmware diagnostik).
void releaseHolds();

// Kamera + MAX30102 ke mode hemat daya, WiFi mati, deep sleep SLEEP_WAKE_S. Tidak kembali.
void sleepNow(const char *reason);

}  // namespace power_save
