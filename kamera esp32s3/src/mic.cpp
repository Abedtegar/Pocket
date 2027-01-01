// Mikrofon PDM bawaan XIAO ESP32S3 Sense -> paket T_AUDIO (docs/RANCANGAN_HP_ANAK_DAN_SUARA.md bagian 4.1).
//
// Dua task: micTask membaca I2S tanpa pernah menunggu kabel, sendTask mengirim. Penyangga di antaranya di PSRAM,
// karena satu frame gambar bisa memakai kabel sampai USB_SEND_TIMEOUT_MS.
#include "mic.h"

#include <Arduino.h>
#include <driver/i2s_pdm.h>

#include "config.h"
#include "packet.h"
#include "usb_link.h"

static i2s_chan_handle_t g_rx = nullptr;
static QueueHandle_t g_free = nullptr, g_full = nullptr;
static volatile bool g_want = false, g_ok = true;
static volatile uint32_t g_dropped = 0;

static bool openMic() {
  i2s_chan_config_t chan = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);  // PDM RX hanya ada di I2S0
  if (i2s_new_channel(&chan, nullptr, &g_rx) != ESP_OK) return false;
  i2s_pdm_rx_config_t cfg = {
      .clk_cfg = I2S_PDM_RX_CLK_DEFAULT_CONFIG(MIC_RATE),
      .slot_cfg = I2S_PDM_RX_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO),
      .gpio_cfg = {.clk = (gpio_num_t)MIC_CLK_GPIO, .din = (gpio_num_t)MIC_DATA_GPIO, .invert_flags = {}},
  };
  if (i2s_channel_init_pdm_rx_mode(g_rx, &cfg) == ESP_OK && i2s_channel_enable(g_rx) == ESP_OK) return true;
  i2s_del_channel(g_rx);
  g_rx = nullptr;
  return false;
}

static void closeMic() {
  i2s_channel_disable(g_rx);
  i2s_del_channel(g_rx);
  g_rx = nullptr;
}

static void micTask(void *) {
  static packet::Audio tmp;
  uint32_t pos = 0;
  size_t n = 0;  // byte di tmp.pcm
  for (;;) {
    if (!g_want) {
      if (g_rx) closeMic();
      vTaskDelay(pdMS_TO_TICKS(100));
      continue;
    }
    if (!g_rx) {
      g_ok = openMic();
      if (!g_ok) {
        usb_link::log("mikrofon gagal dinyalakan");
        vTaskDelay(pdMS_TO_TICKS(5000));
        continue;
      }
      n = 0;
    }
    size_t got = 0;
    i2s_channel_read(g_rx, (uint8_t *)tmp.pcm + n, sizeof(tmp.pcm) - n, &got, 200);
    n += got;
    if (n < sizeof(tmp.pcm)) continue;
    n = 0;
    tmp.first = pos;
    pos += packet::AUDIO_SAMPLES;
    for (int16_t &s : tmp.pcm) {
      int v = s * MIC_GAIN;
      s = v > 32767 ? 32767 : v < -32768 ? -32768 : v;
    }
    packet::Audio *slot;
    if (xQueueReceive(g_free, &slot, 0) != pdTRUE) {
      g_dropped = g_dropped + 1;  // Pi mengisi celahnya dengan hening menurut nomor sampel
      continue;
    }
    *slot = tmp;
    xQueueSend(g_full, &slot, 0);
  }
}

static void sendTask(void *) {
  packet::Audio *slot;
  for (;;) {
    xQueueReceive(g_full, &slot, portMAX_DELAY);
    if (g_want) usb_link::send(packet::T_AUDIO, (const uint8_t *)slot, sizeof(*slot));
    xQueueSend(g_free, &slot, 0);
  }
}

void mic::start() {
  auto *pool = (packet::Audio *)ps_malloc(sizeof(packet::Audio) * MIC_QUEUE);
  if (!pool) {
    g_ok = false;
    usb_link::log("mikrofon: PSRAM tidak cukup");
    return;
  }
  g_free = xQueueCreate(MIC_QUEUE, sizeof(packet::Audio *));
  g_full = xQueueCreate(MIC_QUEUE, sizeof(packet::Audio *));
  for (int i = 0; i < MIC_QUEUE; i++) {
    packet::Audio *slot = pool + i;
    xQueueSend(g_free, &slot, 0);
  }
  xTaskCreatePinnedToCore(micTask, "mic", 4096, nullptr, 5, nullptr, 0);
  xTaskCreatePinnedToCore(sendTask, "mic_tx", 4096, nullptr, 4, nullptr, 0);
}

void mic::setEnabled(bool on) { g_want = on; }
bool mic::ok() { return g_ok; }
uint32_t mic::dropped() { return g_dropped; }
