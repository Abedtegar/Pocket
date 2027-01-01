#pragma once
#include <stdint.h>

namespace mic {
void start();                 // buat task; mikrofon tetap mati sampai setEnabled(true)
void setEnabled(bool on);
bool ok();                    // false = gagal dinyalakan
uint32_t dropped();           // paket yang dibuang karena kabel penuh
}
