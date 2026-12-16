#include "power_save.h"

#include <WiFi.h>
#include <driver/gpio.h>
#include <esp_sleep.h>

#include "camera_pins.h"
#include "camera_server.h"
#include "config.h"
#include "heart_rate.h"
#include "secrets.h"

// Bertahan selama deep sleep: berapa kali bangun-pindai sejak mulai tidur.
RTC_DATA_ATTR static uint32_t g_bangun = 0;

static void deepSleep() {
  // LED onboard aktif LOW: tahan HIGH (mati) supaya tidak menyala redup saat pin mengambang.
  // Hanya pin LED (GPIO21, pad RTC) yang ditahan. JANGAN gpio_deep_sleep_hold_en(): itu
  // mengunci SEMUA pad digital (XCLK, SCCB, data kamera) dan kuncinya bertahan setelah bangun.
  pinMode(LED_GPIO_NUM, OUTPUT);
  digitalWrite(LED_GPIO_NUM, HIGH);
  gpio_hold_en((gpio_num_t)LED_GPIO_NUM);
  esp_sleep_enable_timer_wakeup((uint64_t)SLEEP_WAKE_S * 1000000ULL);
  Serial.flush();
  esp_deep_sleep_start();
}

// Pindai aktif khusus SSID kita (~1-2 s), lalu matikan radio lagi.
static bool ssidTerlihat() {
  WiFi.mode(WIFI_STA);
  int n = WiFi.scanNetworks(false, false, false, 120, 0, WIFI_SSID);
  bool ada = false;
  for (int i = 0; i < n; i++) {
    if (WiFi.SSID(i) == WIFI_SSID) {
      ada = true;
      break;
    }
  }
  WiFi.scanDelete();
  WiFi.mode(WIFI_OFF);
  return ada;
}

void power_save::releaseHolds() {
  // Lepas kunci pad dari tidur sebelumnya (termasuk sisa firmware lama yang mengunci semua pad).
  gpio_deep_sleep_hold_dis();
  static const int pins[] = {LED_GPIO_NUM, XCLK_GPIO_NUM, SIOD_GPIO_NUM, SIOC_GPIO_NUM, PCLK_GPIO_NUM,
                             VSYNC_GPIO_NUM, HREF_GPIO_NUM, Y2_GPIO_NUM, Y3_GPIO_NUM, Y4_GPIO_NUM,
                             Y5_GPIO_NUM, Y6_GPIO_NUM, Y7_GPIO_NUM, Y8_GPIO_NUM, Y9_GPIO_NUM};
  for (int p : pins) gpio_hold_dis((gpio_num_t)p);
}

void power_save::checkWake() {
  releaseHolds();
  if (esp_sleep_get_wakeup_cause() != ESP_SLEEP_WAKEUP_TIMER) {
    g_bangun = 0;  // power-on / reset biasa
    return;
  }
  g_bangun++;
  if (ssidTerlihat()) {
    Serial.printf("[sleep] bangun ke-%u: %s terlihat -> boot normal\n", g_bangun, WIFI_SSID);
    g_bangun = 0;
    return;
  }
  Serial.printf("[sleep] bangun ke-%u: %s tidak terlihat -> tidur %d s lagi\n", g_bangun, WIFI_SSID,
                SLEEP_WAKE_S);
  deepSleep();
}

void power_save::sleepNow(const char *reason) {
  Serial.printf("[sleep] %s -> kamera & sensor HR dimatikan, deep sleep (cek WiFi tiap %d s)\n", reason,
                SLEEP_WAKE_S);
  camera_server::standby();
  heart_rate::shutdown();
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
  deepSleep();
}
