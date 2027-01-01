#pragma once
#include <Arduino.h>

// Tuning parameter sensor kamera lapis 1 (plan.md 5.6).
// Pesan "camera set" boleh sebagian; nilai di luar rentang ditolak dan dilaporkan di field "errors"
// pada "camera state". Nilai disimpan di NVS (bertahan reboot).
namespace camera_tuning {

void begin();                                      // muat NVS lalu terapkan ke sensor (dipanggil camera::init)
bool applyJson(const char *json, size_t len);      // false bila JSON tidak bisa diparse
String stateJson();                                // seluruh parameter aktif + sensor + errors dari set terakhir

}  // namespace camera_tuning
