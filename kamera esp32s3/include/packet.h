#pragma once
// Paket kamera lewat USB serial (docs/SMART_VEST.md bagian 3). HARUS cocok dengan
// sbc/guardian/ingest/usb_protocol.py; keduanya diuji silang oleh sbc/tests/test_firmware_packet.py.
// Header ini tanpa Arduino supaya bisa dikompilasi di komputer. Semua angka little-endian,
// sama dengan urutan byte ESP32.
#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace packet {

enum Type : uint8_t {
  T_FRAME = 0x01, T_STATUS = 0x02, T_CAMERA_STATE = 0x03, T_LOG = 0x04, T_AUDIO = 0x05,  // XIAO -> Pi
  T_CAMERA_SET = 0x10, T_CMD = 0x11,                                                     // Pi -> XIAO
};

static const size_t HEADER_SIZE = 16;
static const uint32_t MAX_PAYLOAD = 262144;

inline uint32_t crc32(uint32_t crc, const uint8_t *d, size_t n) {  // sama dengan zlib.crc32
  static const uint32_t T[16] = {0x00000000, 0x1db71064, 0x3b6e20c8, 0x26d930ac, 0x76dc4190, 0x6b6b51f4,
                                 0x4db26158, 0x5005713c, 0xedb88320, 0xf00f9344, 0xd6d6a3e8, 0xcb61b38c,
                                 0x9b64c2b0, 0x86d3d2d4, 0xa00ae278, 0xbdbdf21c};
  crc = ~crc;
  while (n--) {
    crc ^= *d++;
    crc = (crc >> 4) ^ T[crc & 15];
    crc = (crc >> 4) ^ T[crc & 15];
  }
  return ~crc;
}

inline void writeHeader(uint8_t out[HEADER_SIZE], uint8_t type, uint16_t seq, const uint8_t *payload, uint32_t len) {
  memcpy(out, "GDV1", 4);
  out[4] = type;
  out[5] = 0;
  memcpy(out + 6, &seq, 2);
  memcpy(out + 8, &len, 4);
  uint32_t crc = crc32(crc32(0, out + 4, 8), payload, len);
  memcpy(out + 12, &crc, 4);
}

// Isi paket T_AUDIO: nomor sampel pertama u32 + PCM16 mono 16 kHz.
static const size_t AUDIO_SAMPLES = 512;  // 32 ms
struct Audio {
  uint32_t first;
  int16_t pcm[AUDIO_SAMPLES];
};
static_assert(sizeof(Audio) == 4 + AUDIO_SAMPLES * 2, "isi paket audio harus rapat");

// Penerima untuk perintah dari Pi (isi kecil). Paket rusak / terlalu besar dilewati.
template <size_t MAX>
class Parser {
 public:
  // Masukkan satu byte; true = paket utuh tersedia di type()/data()/size() sampai push() berikutnya.
  bool push(uint8_t b) {
    if (done_) { drop(HEADER_SIZE + len_); done_ = false; }
    buf_[n_++] = b;
    return scan();
  }
  // Setelah push() bernilai true: cek apakah masih ada paket utuh lain di penampung.
  bool next() {
    if (done_) { drop(HEADER_SIZE + len_); done_ = false; }
    return scan();
  }
  uint8_t type() const { return buf_[4]; }
  const uint8_t *data() const { return buf_ + HEADER_SIZE; }
  size_t size() const { return len_; }

 private:
  void drop(size_t k) {
    memmove(buf_, buf_ + k, n_ - k);
    n_ -= k;
  }
  bool scan() {
    for (;;) {
      size_t i = 0;
      while (i < n_ && memcmp(buf_ + i, "GDV1", n_ - i < 4 ? n_ - i : 4)) i++;
      if (i) drop(i);
      if (n_ < HEADER_SIZE) return false;
      memcpy(&len_, buf_ + 8, 4);
      if (len_ > MAX) { drop(4); continue; }
      if (n_ < HEADER_SIZE + len_) return false;
      uint32_t crc;
      memcpy(&crc, buf_ + 12, 4);
      if (crc32(crc32(0, buf_ + 4, 8), buf_ + HEADER_SIZE, len_) != crc) { drop(4); continue; }
      return done_ = true;
    }
  }
  uint8_t buf_[HEADER_SIZE + MAX];
  size_t n_ = 0;
  uint32_t len_ = 0;
  bool done_ = false;
};

}  // namespace packet
