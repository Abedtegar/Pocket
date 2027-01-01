#include "usb_link.h"

#include <ArduinoJson.h>

#include "camera.h"
#include "camera_tuning.h"
#include "config.h"
#include "mic.h"
#include "packet.h"

static SemaphoreHandle_t g_tx_lock = nullptr;
static uint16_t g_seq = 0;
static packet::Parser<1024> g_parser;

void usb_link::begin() {
  g_tx_lock = xSemaphoreCreateMutex();
  Serial.end();  // core sudah membukanya saat boot; ukuran buffer hanya bisa diganti sebelum begin()
  Serial.setTxBufferSize(USB_TX_BUFFER);
  Serial.setRxBufferSize(USB_RX_BUFFER);
  Serial.begin(115200);
  Serial.setTxTimeoutMs(20);
}

// Tulis sampai habis atau sampai tenggat. Paket yang terpotong dibuang penerima lewat CRC.
static bool writeAll(const uint8_t *d, size_t n, uint32_t t0) {
  while (n) {
    size_t w = Serial.write(d, n > 2048 ? 2048 : n);
    d += w;
    n -= w;
    if (n && millis() - t0 > USB_SEND_TIMEOUT_MS) return false;
    if (!w) vTaskDelay(pdMS_TO_TICKS(2));
  }
  return true;
}

bool usb_link::send(uint8_t type, const uint8_t *data, size_t len) {
  if (len > packet::MAX_PAYLOAD) return false;
  xSemaphoreTake(g_tx_lock, portMAX_DELAY);
  uint8_t head[packet::HEADER_SIZE];
  packet::writeHeader(head, type, g_seq++, data, len);
  uint32_t t0 = millis();
  bool ok = writeAll(head, sizeof(head), t0) && writeAll(data, len, t0);
  xSemaphoreGive(g_tx_lock);
  return ok;
}

void usb_link::log(const char *fmt, ...) {
  char buf[200];
  va_list ap;
  va_start(ap, fmt);
  int n = vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  if (n <= 0) return;
  send(packet::T_LOG, (const uint8_t *)buf, n < (int)sizeof(buf) ? n : sizeof(buf) - 1);
}

static void sendStatus() {
  JsonDocument doc;
  doc["uptime"] = millis() / 1000;
  doc["heap"] = ESP.getFreeHeap();
  doc["cam_ok"] = camera::ok();
  doc["fps"] = roundf(camera::fps() * 10) / 10;
  doc["dropped"] = camera::dropped();
  doc["mic_ok"] = mic::ok();
  doc["mic_dropped"] = mic::dropped();
  doc["fw"] = FW_VERSION;
  char buf[256];
  size_t n = serializeJson(doc, buf, sizeof(buf));
  usb_link::send(packet::T_STATUS, (const uint8_t *)buf, n);
}

static void sendState() {
  String st = camera_tuning::stateJson();
  usb_link::send(packet::T_CAMERA_STATE, (const uint8_t *)st.c_str(), st.length());
}

static void handle(uint8_t type, const uint8_t *data, size_t len) {
  if (type == packet::T_CAMERA_SET) {
    camera_tuning::applyJson((const char *)data, len);
    sendState();
  } else if (type == packet::T_CMD) {
    JsonDocument doc;
    if (deserializeJson(doc, (const char *)data, len)) return;
    if (doc["hello"] | false) {
      sendStatus();
      sendState();
    }
    if (doc["stream"].is<bool>()) camera::setEnabled(doc["stream"].as<bool>());
    if (doc["mic"].is<bool>()) mic::setEnabled(doc["mic"].as<bool>());
    if (doc["reboot"] | false) {
      usb_link::log("perintah reboot");
      delay(200);
      ESP.restart();
    }
  }
}

static void commTask(void *) {
  uint32_t last = 0;
  for (;;) {
    while (Serial.available()) {
      int b = Serial.read();
      if (b < 0) break;
      for (bool ready = g_parser.push((uint8_t)b); ready; ready = g_parser.next())
        handle(g_parser.type(), g_parser.data(), g_parser.size());
    }
    if (millis() - last >= STATUS_MS) {
      last = millis();
      sendStatus();
    }
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

void usb_link::start() { xTaskCreatePinnedToCore(commTask, "usb", 8192, nullptr, 3, nullptr, 0); }
