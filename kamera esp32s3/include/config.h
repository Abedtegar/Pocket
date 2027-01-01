#pragma once
// Konstanta firmware kamera vest.

#define FW_VERSION "3.1.0"

// Frame buffer dialokasikan untuk resolusi terbesar yang boleh dipilih dari web (SVGA). Resolusi aktif lalu
// diturunkan sesuai preset (default QVGA). Init di resolusi kecil lalu menaikkannya belakangan membuat
// buffer JPEG kekecilan.
#define CAMERA_MAX_FRAMESIZE FRAMESIZE_SVGA
#define CAMERA_XCLK_HZ 20000000
#define CAMERA_MAX_FPS 15         // sama dengan api.stream_max_fps di sbc/config.yaml
#define CAMERA_RETRY_MS 5000      // jeda coba lagi bila kamera tidak terdeteksi / berhenti merespons

#define USB_TX_BUFFER 16384
#define USB_RX_BUFFER 2048
#define USB_SEND_TIMEOUT_MS 300   // Pi tidak membaca selama ini -> paket dibuang, bukan diantrekan
#define STATUS_MS 2000

// Mikrofon PDM bawaan papan Sense. Menyala hanya setelah Pi mengirim {"mic": true}.
#define MIC_RATE 16000            // sama dengan RATE di sbc/guardian/audio/mic.py
#define MIC_CLK_GPIO 42
#define MIC_DATA_GPIO 41
#define MIC_GAIN 2                // penguatan digital; naikkan bila suara biasa terlalu pelan. VERIFIKASI di vest
#define MIC_QUEUE 16              // paket di PSRAM = 0,5 s, menahan saat satu frame memakai kabel
