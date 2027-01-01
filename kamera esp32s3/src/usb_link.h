#pragma once
#include <Arduino.h>

// Sambungan USB serial ke Orange Pi: semua keluaran, termasuk log, dikirim sebagai paket (include/packet.h).
// Jangan memakai Serial.print langsung: teks di tengah paket merusak paket itu.
namespace usb_link {

void begin();  // panggil pertama kali di setup()
void start();  // jalankan task penerima perintah + status berkala
bool send(uint8_t type, const uint8_t *data, size_t len);  // false = dibuang karena USB penuh / tidak dibaca
void log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

}  // namespace usb_link
