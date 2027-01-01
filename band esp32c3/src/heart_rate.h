#pragma once
#include <Arduino.h>

// MAX30102 (I2C 0x57) -> bpm. Task sendiri, ~100 sampel per detik.
namespace heart_rate {

void begin();   // sensor yang tidak terdeteksi dicoba lagi terus
int bpm();      // median HR_JENDELA detak terakhir; 0 bila belum terkunci / lepas / denyut hilang
bool finger();  // sensor menempel di kulit
long ir();      // nilai IR mentah terakhir (untuk kalibrasi)

}  // namespace heart_rate
