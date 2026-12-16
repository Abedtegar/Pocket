// Firmware diagnostik kamera (env camdiag). Bukan bagian firmware utama.
//   pio run -e camdiag -t upload && pio device monitor
// Mengecek: short/stuck pin sebelum init, init sensor, aktivitas tiap sinyal DVP
// (VSYNC/HREF/PCLK/D0-D7) setelah XCLK jalan, dan pengambilan frame pada 20 MHz dan 10 MHz.
#include <Arduino.h>
#include <driver/gpio.h>
#include <esp_camera.h>
#include <esp_log.h>

#include "camera_pins.h"

struct Pin {
  const char *name;
  int gpio;
};
static const Pin PINS[] = {
    {"PCLK", PCLK_GPIO_NUM}, {"VSYNC", VSYNC_GPIO_NUM}, {"HREF", HREF_GPIO_NUM},
    {"D0(Y2)", Y2_GPIO_NUM}, {"D1(Y3)", Y3_GPIO_NUM},   {"D2(Y4)", Y4_GPIO_NUM},
    {"D3(Y5)", Y5_GPIO_NUM}, {"D4(Y6)", Y6_GPIO_NUM},   {"D5(Y7)", Y7_GPIO_NUM},
    {"D6(Y8)", Y8_GPIO_NUM}, {"D7(Y9)", Y9_GPIO_NUM},
};
static const int NPINS = sizeof(PINS) / sizeof(PINS[0]);

// Lepas kunci pad sisa deep sleep firmware utama (gpio hold bertahan melewati reset/upload).
static void releaseHolds() {
  gpio_deep_sleep_hold_dis();
  static const int extra[] = {LED_GPIO_NUM, XCLK_GPIO_NUM, SIOD_GPIO_NUM, SIOC_GPIO_NUM};
  for (int i = 0; i < NPINS; i++) gpio_hold_dis((gpio_num_t)PINS[i].gpio);
  for (int p : extra) gpio_hold_dis((gpio_num_t)p);
}

// Sebelum kamera diinit: baca tiap pin dengan pull-up lalu pull-down. Sensor belum
// menyetir bus, jadi pin yang tetap 0 dengan pull-up = curiga short ke GND, yang tetap 1
// dengan pull-down = curiga short ke 3V3. Lalu tarik satu pin LOW (output) dan lihat pin
// lain yang ikut LOW = curiga jembatan solder antar-pin.
static void preInitShortTest() {
  Serial.println("\n=== 1. Tes short sebelum init (indikatif) ===");
  for (int i = 0; i < NPINS; i++) {
    gpio_num_t g = (gpio_num_t)PINS[i].gpio;
    gpio_reset_pin(g);
    gpio_set_direction(g, GPIO_MODE_INPUT);
    gpio_set_pull_mode(g, GPIO_PULLUP_ONLY);
    delay(2);
    int up = gpio_get_level(g);
    gpio_set_pull_mode(g, GPIO_PULLDOWN_ONLY);
    delay(2);
    int down = gpio_get_level(g);
    const char *v = (up == 1 && down == 0) ? "ok (mengambang)"
                    : (up == 0 && down == 0) ? "SELALU 0 -> curiga short ke GND / disetir LOW"
                    : (up == 1 && down == 1) ? "SELALU 1 -> curiga short ke 3V3 / disetir HIGH"
                                             : "aneh (terbalik)";
    Serial.printf("  %-7s GPIO%-2d pullup=%d pulldown=%d  %s\n", PINS[i].name, PINS[i].gpio, up, down, v);
  }
  // jembatan antar-pin
  for (int i = 0; i < NPINS; i++)
    gpio_set_pull_mode((gpio_num_t)PINS[i].gpio, GPIO_PULLUP_ONLY);
  bool any = false;
  for (int i = 0; i < NPINS; i++) {
    gpio_num_t g = (gpio_num_t)PINS[i].gpio;
    if (gpio_get_level(g) == 0) continue;  // sudah LOW sendiri: jangan disetir (bisa jadi short)
    gpio_set_direction(g, GPIO_MODE_OUTPUT);
    gpio_set_level(g, 0);
    delay(2);
    for (int j = 0; j < NPINS; j++) {
      if (j == i) continue;
      if (gpio_get_level((gpio_num_t)PINS[j].gpio) == 0) {
        Serial.printf("  JEMBATAN? %s(GPIO%d) LOW ikut menarik %s(GPIO%d)\n", PINS[i].name, PINS[i].gpio,
                      PINS[j].name, PINS[j].gpio);
        any = true;
      }
    }
    gpio_set_direction(g, GPIO_MODE_INPUT);
    gpio_set_pull_mode(g, GPIO_PULLUP_ONLY);
  }
  if (!any) Serial.println("  tidak ada jembatan antar-pin terdeteksi");
  for (int i = 0; i < NPINS; i++) gpio_reset_pin((gpio_num_t)PINS[i].gpio);
}

static bool initCam(int xclk, framesize_t fs) {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM; c.pin_d1 = Y3_GPIO_NUM; c.pin_d2 = Y4_GPIO_NUM; c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM; c.pin_d5 = Y7_GPIO_NUM; c.pin_d6 = Y8_GPIO_NUM; c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM; c.pin_pclk = PCLK_GPIO_NUM; c.pin_vsync = VSYNC_GPIO_NUM;
  c.pin_href = HREF_GPIO_NUM; c.pin_sccb_sda = SIOD_GPIO_NUM; c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM; c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = xclk;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size = fs;
  c.jpeg_quality = 12;
  c.fb_count = 2;
  c.fb_location = CAMERA_FB_IN_PSRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;
  esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) {
    Serial.printf("  init GAGAL 0x%x (%s)\n", err, esp_err_to_name(err));
    return false;
  }
  sensor_t *s = esp_camera_sensor_get();
  Serial.printf("  init OK, sensor PID=0x%04x (OV2640=0x2642 OV3660=0x3660 OV5640=0x5640)\n", s->id.PID);
  return true;
}

// Sampling level tiap pin selama ms milidetik: hitung transisi dan persen HIGH.
static void activityTest(uint32_t ms) {
  Serial.printf("  aktivitas sinyal (%u ms sampling):\n", ms);
  for (int i = 0; i < NPINS; i++) {
    gpio_num_t g = (gpio_num_t)PINS[i].gpio;
    uint32_t n = 0, high = 0, edges = 0;
    int last = gpio_get_level(g);
    uint32_t t0 = millis();
    while (millis() - t0 < ms) {
      int v = gpio_get_level(g);
      high += v;
      if (v != last) edges++;
      last = v;
      n++;
    }
    const char *verdict = edges > 0 ? "aktif" : (high ? "MATI (diam HIGH)" : "MATI (diam LOW)");
    Serial.printf("    %-7s GPIO%-2d transisi=%-7u HIGH=%3u%%  %s\n", PINS[i].name, PINS[i].gpio, edges,
                  (unsigned)(high * 100 / (n ? n : 1)), verdict);
  }
}

static void grabTest() {
  int ok = 0;
  for (int k = 0; k < 5; k++) {
    uint32_t t = millis();
    camera_fb_t *fb = esp_camera_fb_get();
    if (fb) {
      bool soi = fb->len > 2 && fb->buf[0] == 0xFF && fb->buf[1] == 0xD8;
      Serial.printf("  frame %d: %u B %ux%u SOI=%s (%u ms)\n", k, fb->len, fb->width, fb->height,
                    soi ? "ok" : "RUSAK", millis() - t);
      esp_camera_fb_return(fb);
      ok++;
    } else {
      Serial.printf("  frame %d: GAGAL (%u ms)\n", k, millis() - t);
    }
  }
  Serial.printf("  => %d/5 frame berhasil\n", ok);
}

static void pass(const char *title, int xclk, framesize_t fs) {
  Serial.printf("\n=== %s ===\n", title);
  if (!initCam(xclk, fs)) return;
  delay(300);
  activityTest(300);
  grabTest();
  esp_camera_deinit();
  delay(200);
}

#ifdef PINFIND
// Mode pencari pin (env pinfind). LEPAS kabel flex kamera dulu.
// Tes short antar-pin tanpa sensor, lalu GPIO11 (D6/Y8) ditarik HIGH lemah (pull-up internal
// ~45k, aman walau ada short) dan semua pin kamera lain ditarik LOW. Ukur kaki konektor FPC
// terhadap GND: kaki yang ~3,3 V adalah Y8.
static const int TARGET = Y8_GPIO_NUM;

void setup() {
  Serial.begin(115200);
  delay(3000);
  releaseHolds();
  Serial.println("\n\n##### PINFIND (kabel flex kamera harus DILEPAS) #####");
  preInitShortTest();
  for (int i = 0; i < NPINS; i++) {
    gpio_num_t g = (gpio_num_t)PINS[i].gpio;
    gpio_reset_pin(g);
    gpio_set_direction(g, GPIO_MODE_INPUT);
    gpio_set_pull_mode(g, PINS[i].gpio == TARGET ? GPIO_PULLUP_ONLY : GPIO_PULLDOWN_ONLY);
  }
  gpio_reset_pin((gpio_num_t)XCLK_GPIO_NUM);  // XCLK diam
  gpio_set_direction((gpio_num_t)XCLK_GPIO_NUM, GPIO_MODE_INPUT);
  gpio_set_pull_mode((gpio_num_t)XCLK_GPIO_NUM, GPIO_PULLDOWN_ONLY);
  Serial.printf("\nGPIO%d (D6/Y8) ditarik HIGH, pin kamera lain LOW.\n", TARGET);
  Serial.println("Ukur tiap kaki konektor FPC ke GND: yang ~3,3 V = Y8.");
}

void loop() {
  int v = gpio_get_level((gpio_num_t)TARGET);
  Serial.printf("GPIO%d terbaca %d %s\n", TARGET, v,
                v ? "(ok, tidak short ke GND)" : "-> SHORT KE GND / tertarik LOW di board!");
  delay(2000);
}
#else
void setup() {
  Serial.begin(115200);
  delay(3000);
  releaseHolds();
  Serial.println("\n\n##### CAMDIAG mulai #####");
  Serial.printf("PSRAM: %s (%u B)\n", psramFound() ? "ada" : "TIDAK ADA", ESP.getPsramSize());
  esp_log_level_set("cam_hal", ESP_LOG_DEBUG);
  esp_log_level_set("camera", ESP_LOG_DEBUG);

  preInitShortTest();
  pass("2. XCLK 20 MHz, QVGA", 20000000, FRAMESIZE_QVGA);
  pass("3. XCLK 10 MHz, QVGA", 10000000, FRAMESIZE_QVGA);
  Serial.println("\n##### CAMDIAG selesai (ulang tiap 30 s) #####");
}

void loop() {
  delay(30000);
  pass("ulang: XCLK 20 MHz, QVGA", 20000000, FRAMESIZE_QVGA);
}
#endif
