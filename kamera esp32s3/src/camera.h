#pragma once
#include <Arduino.h>

// Kamera: init, ambil frame, kirim ke Orange Pi lewat usb_link. Selalu frame terbaru, tanpa antrean.
namespace camera {

bool init();               // esp_camera_init; false = kamera tidak terdeteksi. Aman dipanggil ulang
void start();              // jalankan task frame (init ulang sendiri bila kamera berhenti merespons)
void lock();               // mutex akses sensor/frame buffer (dipakai juga oleh tuning)
void unlock();
void setEnabled(bool on);  // perintah {"stream": bool}
void setFps(int fps);      // laju kirim paling tinggi, dari camera_tuning
bool ok();                 // false bila kamera tidak terdeteksi / berulang kali gagal mengambil frame
float fps();
uint32_t dropped();        // frame yang dibuang karena USB penuh
const char *sensorName();  // OV2640 / OV3660 / OV5640 / unknown

}  // namespace camera
