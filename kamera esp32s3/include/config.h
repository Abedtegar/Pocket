#pragma once
// Konstanta firmware kamera vest.

#define FW_VERSION "3.0.0"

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
