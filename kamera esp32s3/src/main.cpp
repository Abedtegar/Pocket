/*
 * GUIDEO - firmware kamera vest (Seeed XIAO ESP32S3 Sense), docs/SMART_VEST.md bagian 3
 *
 * Hanya mengirim gambar, suara, dan status ke Orange Pi lewat kabel USB; tanpa Wi-Fi dan Bluetooth.
 * Deteksi, alarm, dan notifikasi ada di Orange Pi (folder sbc/).
 *
 *   camera.cpp        - kamera + task frame                      (core 1)
 *   mic.cpp           - mikrofon PDM, hanya bila diminta Pi    (core 0)
 *   camera_tuning.cpp - parameter sensor, disimpan di NVS
 *   usb_link.cpp      - paket USB, perintah dari Pi, status 2 s  (core 0)
 */
#include <Arduino.h>

#include "camera.h"
#include "config.h"
#include "mic.h"
#include "usb_link.h"

void setup() {
  usb_link::begin();
  usb_link::log("kamera vest " FW_VERSION);
  camera::init();  // gagal -> dicoba lagi oleh task kamera; status tetap terkirim
  usb_link::start();
  camera::start();
  mic::start();
}

void loop() { vTaskDelete(nullptr); }  // semua kerja ada di task
