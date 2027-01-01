#include "camera.h"

#include <esp_camera.h>

#include <atomic>

#include "camera_pins.h"
#include "camera_tuning.h"
#include "config.h"
#include "packet.h"
#include "usb_link.h"

static SemaphoreHandle_t g_lock = nullptr;
static std::atomic<bool> g_enabled{true};
static std::atomic<bool> g_ok{false};
static std::atomic<uint32_t> g_min_ms{66};
static std::atomic<float> g_fps{0};
static std::atomic<uint32_t> g_dropped{0};
static const char *g_sensor_name = "unknown";

void camera::lock() { xSemaphoreTake(g_lock, portMAX_DELAY); }
void camera::unlock() { xSemaphoreGive(g_lock); }
bool camera::ok() { return g_ok; }
float camera::fps() { return g_fps; }
uint32_t camera::dropped() { return g_dropped; }
const char *camera::sensorName() { return g_sensor_name; }
void camera::setEnabled(bool on) { g_enabled = on; }
void camera::setFps(int fps) { g_min_ms = 1000 / fps; }

static bool initDriver() {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM;
  c.pin_d1 = Y3_GPIO_NUM;
  c.pin_d2 = Y4_GPIO_NUM;
  c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM;
  c.pin_d5 = Y7_GPIO_NUM;
  c.pin_d6 = Y8_GPIO_NUM;
  c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM;
  c.pin_pclk = PCLK_GPIO_NUM;
  c.pin_vsync = VSYNC_GPIO_NUM;
  c.pin_href = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM;
  c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM;
  c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = CAMERA_XCLK_HZ;
  c.pixel_format = PIXFORMAT_JPEG;
  c.jpeg_quality = 12;

  if (psramFound()) {
    c.frame_size = CAMERA_MAX_FRAMESIZE;  // buffer cukup untuk resolusi terbesar
    c.fb_count = 2;
    c.fb_location = CAMERA_FB_IN_PSRAM;
    c.grab_mode = CAMERA_GRAB_LATEST;     // selalu frame terbaru, tidak menumpuk
  } else {
    usb_link::log("PSRAM tidak terdeteksi: maksimal QVGA, 1 buffer");
    c.frame_size = FRAMESIZE_QVGA;
    c.fb_count = 1;
    c.fb_location = CAMERA_FB_IN_DRAM;
    c.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  }

  esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) {
    usb_link::log("kamera tidak terdeteksi (0x%x), periksa konektor papan kamera", err);
    return false;
  }

  sensor_t *s = esp_camera_sensor_get();
  switch (s->id.PID) {
    case OV2640_PID: g_sensor_name = "OV2640"; break;
    case OV3660_PID: g_sensor_name = "OV3660"; break;
    case OV5640_PID: g_sensor_name = "OV5640"; break;
    default: g_sensor_name = "unknown"; break;
  }
  s->set_framesize(s, FRAMESIZE_QVGA);  // default; nilai NVS diterapkan camera_tuning
  return true;
}

bool camera::init() {
  if (!g_lock) g_lock = xSemaphoreCreateMutex();
  lock();
  esp_camera_deinit();  // tidak berpengaruh bila belum pernah init
  bool ok = initDriver();
  unlock();
  if (ok) {
    camera_tuning::begin();
    usb_link::log("sensor %s siap", g_sensor_name);
  }
  g_ok = ok;
  return ok;
}

static void frameTask(void *) {
  uint32_t frames = 0, t_fps = millis();
  int failed = 0;
  for (;;) {
    uint32_t t0 = millis();
    if (t0 - t_fps >= 2000) {
      g_fps = frames * 1000.0f / (t0 - t_fps);
      frames = 0;
      t_fps = t0;
    }
    if (!g_ok) {
      vTaskDelay(pdMS_TO_TICKS(CAMERA_RETRY_MS));
      camera::init();
      failed = 0;
      continue;
    }
    if (!g_enabled) {
      vTaskDelay(pdMS_TO_TICKS(100));
      continue;
    }

    camera::lock();
    camera_fb_t *fb = esp_camera_fb_get();
    camera::unlock();
    if (!fb) {
      if (++failed >= 10) g_ok = false;
      vTaskDelay(pdMS_TO_TICKS(20));
      continue;
    }
    failed = 0;
    if (usb_link::send(packet::T_FRAME, fb->buf, fb->len)) frames++;
    else g_dropped++;
    esp_camera_fb_return(fb);

    uint32_t used = millis() - t0, min_ms = g_min_ms;
    vTaskDelay(pdMS_TO_TICKS(used < min_ms ? min_ms - used : 1));
  }
}

void camera::start() { xTaskCreatePinnedToCore(frameTask, "cam", 6144, nullptr, 2, nullptr, 1); }
