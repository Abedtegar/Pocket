/*
 * GUIDEO - firmware band detak jantung (ESP32-C3 Super Mini + MAX30102), docs/SMART_VEST.md bagian 4
 *
 * BLE peripheral dengan service standar Heart Rate. Format HARUS cocok dengan
 * sbc/guardian/sensors/band.py. Data hanya dikirim ke penyambung yang terenkripsi dan berpasangan; setelah
 * punya satu pasangan, perangkat lain tidak bisa menyambung sampai pasangan dihapus (tahan BOOT 5 detik).
 */
#include <Arduino.h>
#include <NimBLEDevice.h>

#include <atomic>

#include "config.h"
#include "heart_rate.h"

static const char *DIAG_SERVICE = "6e1d0001-5d1c-4f0a-9a53-47554944454f";
static const char *DIAG_CHAR = "6e1d0002-5d1c-4f0a-9a53-47554944454f";

static NimBLEServer *g_server;
static NimBLECharacteristic *g_hr, *g_diag;
#if BATTERY_ENABLED
static NimBLECharacteristic *g_batt;
#endif
static const uint16_t NO_CONN = 0xFFFF;
static std::atomic<uint16_t> g_conn{NO_CONN};
static std::atomic<bool> g_secure{false};
static std::atomic<uint32_t> g_connected_at{0};

static void startAdvertising() {
  NimBLEAdvertising *adv = NimBLEDevice::getAdvertising();
  const bool bonded = NimBLEDevice::getNumBonds() > 0;
  if (bonded) NimBLEDevice::whiteListAdd(NimBLEDevice::getBondedAddress(0));
  adv->setScanFilter(false, bonded);  // siapa pun boleh melihat, hanya pasangan yang boleh menyambung
  adv->start();
  Serial.printf("[ble] menunggu %s\n", bonded ? "Orange Pi pasangan" : "pairing pertama");
}

class ServerCallbacks : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer *, NimBLEConnInfo &info) override {
    g_secure = false;
    g_connected_at = millis();
    g_conn = info.getConnHandle();
    NimBLEDevice::startSecurity(info.getConnHandle());
  }
  void onDisconnect(NimBLEServer *, NimBLEConnInfo &, int reason) override {
    Serial.printf("[ble] terputus (%d)\n", reason);
    g_secure = false;
    g_conn = NO_CONN;
    startAdvertising();
  }
  void onAuthenticationComplete(NimBLEConnInfo &info) override {
    g_secure = info.isEncrypted() && info.isBonded();
    Serial.printf("[ble] %s\n", g_secure ? "terenkripsi" : "pairing ditolak");
    if (!g_secure) g_server->disconnect(info.getConnHandle());
  }
};

static void checkBondReset() {
  static uint32_t since = 0;
  if (digitalRead(PIN_BOOT) == HIGH) {
    since = 0;
    return;
  }
  if (!since) since = millis();
  if (millis() - since < BOND_RESET_MS) return;
  Serial.println("[ble] pasangan dihapus, mulai ulang");
  NimBLEDevice::deleteAllBonds();
  while (digitalRead(PIN_BOOT) == LOW) delay(20);  // BOOT ditekan saat reset = masuk mode upload
  delay(200);
  ESP.restart();
}

#if BATTERY_ENABLED
static uint8_t batteryPct() {
  uint32_t mv = 0;
  for (int i = 0; i < 16; i++) mv += analogReadMilliVolts(BATTERY_PIN);
  mv = mv / 16 * 2;  // pembagi tegangan 2x100k
  static const uint16_t C[][2] = {{4200, 100}, {3850, 60}, {3700, 30}, {3500, 10}, {3300, 0}};  // = config.yaml
  if (mv >= C[0][0]) return 100;
  for (int i = 1; i < 5; i++)
    if (mv >= C[i][0]) return C[i][1] + (mv - C[i][0]) * (C[i - 1][1] - C[i][1]) / (C[i - 1][0] - C[i][0]);
  return 0;
}
#endif

static void notifyAll(uint16_t conn) {
  const bool contact = heart_rate::finger();
  const int bpm = contact ? heart_rate::bpm() : 0;
  // 0x2A37: bit 2 = mendukung info kontak, bit 1 = sensor menempel, nilai 8-bit
  uint8_t hr[2] = {(uint8_t)(contact ? 0x06 : 0x04), (uint8_t)bpm};
  g_hr->notify(hr, sizeof(hr), conn);

  int8_t rssi = 0;
  ble_gap_conn_rssi(conn, &rssi);
  uint32_t ir = heart_rate::ir();
  uint8_t diag[5];
  memcpy(diag, &ir, 4);
  diag[4] = (uint8_t)rssi;
  g_diag->notify(diag, sizeof(diag), conn);

#if BATTERY_ENABLED
  static uint32_t last = 0;
  static uint16_t last_conn = NO_CONN;
  if (last_conn != conn || millis() - last >= BATTERY_MS) {
    last = millis();
    last_conn = conn;
    uint8_t pct = batteryPct();
    g_batt->setValue(pct);
    g_batt->notify(&pct, 1, conn);
  }
#endif
}

void setup() {
  setCpuFrequencyMhz(80);  // cukup untuk BLE + sensor, lebih hemat baterai
  Serial.begin(115200);
  pinMode(PIN_BOOT, INPUT_PULLUP);

  NimBLEDevice::init(BLE_NAME);
  NimBLEDevice::setPower(BLE_TX_DBM);
  NimBLEDevice::setSecurityAuth(true, false, true);  // bonding, tanpa PIN, Secure Connections
  NimBLEDevice::setSecurityIOCap(BLE_HS_IO_NO_INPUT_OUTPUT);

  g_server = NimBLEDevice::createServer();
  static ServerCallbacks callbacks;
  g_server->setCallbacks(&callbacks, false);

  NimBLEService *s = g_server->createService("180D");
  g_hr = s->createCharacteristic("2A37", NIMBLE_PROPERTY::NOTIFY);
  s = g_server->createService("180A");
  s->createCharacteristic("2A26", NIMBLE_PROPERTY::READ)->setValue(FW_VERSION);
  s = g_server->createService(DIAG_SERVICE);
  g_diag = s->createCharacteristic(DIAG_CHAR, NIMBLE_PROPERTY::NOTIFY);
#if BATTERY_ENABLED
  s = g_server->createService("180F");
  g_batt = s->createCharacteristic("2A19", NIMBLE_PROPERTY::READ | NIMBLE_PROPERTY::READ_ENC | NIMBLE_PROPERTY::NOTIFY);
#endif
  g_server->start();

  NimBLEAdvertising *adv = NimBLEDevice::getAdvertising();
  adv->addServiceUUID("180D");
  adv->setName(BLE_NAME);
  adv->enableScanResponse(true);

  heart_rate::begin();
  startAdvertising();
  Serial.printf("band " FW_VERSION ", alamat %s\n", NimBLEDevice::getAddress().toString().c_str());
}

void loop() {
  static uint32_t last = 0;
  checkBondReset();
  const uint16_t conn = g_conn;
  if (conn != NO_CONN) {
    if (!g_secure && millis() - g_connected_at > ENCRYPT_TIMEOUT_MS) {
      Serial.println("[ble] tidak terenkripsi, diputus");
      g_connected_at = millis();
      g_server->disconnect(conn);
    } else if (g_secure && millis() - last >= NOTIFY_MS) {
      last = millis();
      notifyAll(conn);
    }
  }
  delay(20);
}
