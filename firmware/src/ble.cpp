#include "ble.h"

#include <NimBLEDevice.h>
#include <esp_mac.h>

#include <atomic>

#include "config.h"

namespace ble {
namespace {

// 128-bit UUIDs for the CARDio service. Must match the app (CardProtocol.swift).
constexpr char kServiceUuid[] = "49d50001-1061-4b7e-b4f6-d6eab3d3c6ca";
constexpr char kTelemetryUuid[] = "49d50002-1061-4b7e-b4f6-d6eab3d3c6ca";
constexpr char kCommandUuid[] = "49d50003-1061-4b7e-b4f6-d6eab3d3c6ca";

constexpr uint8_t kTelemetryVersion = 1;
constexpr size_t kTelemetryHeader = 18;

enum Opcode : uint8_t { kOpDemo = 1, kOpReadout = 2, kOpReboot = 3 };

NimBLEServer* server = nullptr;
NimBLECharacteristic* telemetry = nullptr;
NimBLECharacteristic* heartRate = nullptr;
QueueHandle_t commandQueue = nullptr;

String deviceName;  // "CARDio-A1B2"
std::atomic<uint16_t> mtu{23};
std::atomic<uint16_t> connHandle{BLE_HS_CONN_HANDLE_NONE};
std::atomic<bool> wantParams{false};  // ask the phone for a shorter connection interval
uint8_t seq = 0;
uint32_t lastHeartRate = 0;

void queueCommand(Command::Type type, float value) {
  const Command c{type, value};
  xQueueSend(commandQueue, &c, 0);
}

void putU16(uint8_t* p, uint32_t v) {
  v = std::min<uint32_t>(v, 0xFFFF);
  p[0] = uint8_t(v);
  p[1] = uint8_t(v >> 8);
}

uint32_t scaled(float value, float scale) { return value > 0 ? uint32_t(lroundf(value * scale)) : 0; }

// --- callbacks (BLE host task) ------------------------------------------------

class ServerCallbacks : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer*, NimBLEConnInfo& info) override {
    connHandle = info.getConnHandle();
    mtu = info.getMTU();
    wantParams = true;
  }
  void onDisconnect(NimBLEServer*, NimBLEConnInfo&, int) override {
    connHandle = BLE_HS_CONN_HANDLE_NONE;
    mtu = 23;
    // Advertising restarts by itself (advertiseOnDisconnect).
  }
  void onMTUChange(uint16_t newMtu, NimBLEConnInfo&) override { mtu = newMtu; }
};

class CommandCallbacks : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic* c, NimBLEConnInfo&) override {
    const NimBLEAttValue v = c->getValue();
    if (v.size() < 1) return;
    const uint8_t* d = v.data();
    const float arg = v.size() >= 3 ? float(d[1] | (d[2] << 8)) : 0.0f;
    switch (d[0]) {
      case kOpDemo: queueCommand(Command::Type::Demo, arg); break;
      case kOpReadout: queueCommand(Command::Type::Readout, arg); break;
      case kOpReboot: queueCommand(Command::Type::Reboot, 0); break;
      default: break;
    }
  }
};

ServerCallbacks serverCallbacks;
CommandCallbacks commandCallbacks;

// Heart Rate Measurement (0x2A37): flags, 8-bit BPM, optional RR interval.
void sendHeartRate(const Frame& f) {
  uint8_t buf[4];
  size_t n = 0;
  const bool rr = f.ibiMs > 0;
  // bit 1-2: sensor contact supported (bit 2) and detected (bit 1); bit 4: RR present.
  buf[n++] = uint8_t((f.finger ? 0x06 : 0x04) | (rr ? 0x10 : 0x00));
  buf[n++] = f.locked ? uint8_t(std::min(255L, lroundf(f.bpm))) : 0;
  if (rr) {
    putU16(buf + n, scaled(f.ibiMs, 1024.0f / 1000.0f));  // units of 1/1024 s
    n += 2;
  }
  heartRate->notify(buf, n);
}

}  // namespace

void begin() {
  commandQueue = xQueueCreate(8, sizeof(Command));

  // Named after the chip's base MAC address (the one printed on the USB serial
  // port), which never changes.
  uint8_t mac[6];
  esp_read_mac(mac, ESP_MAC_WIFI_STA);
  char name[16];
  snprintf(name, sizeof(name), "CARDio-%02X%02X", mac[4], mac[5]);
  deviceName = name;

  NimBLEDevice::init(deviceName.c_str());
  NimBLEDevice::setMTU(247);

  server = NimBLEDevice::createServer();
  server->setCallbacks(&serverCallbacks, false);
  server->advertiseOnDisconnect(true);

  NimBLEService* hrs = server->createService(NimBLEUUID(uint16_t(0x180D)));
  heartRate = hrs->createCharacteristic(NimBLEUUID(uint16_t(0x2A37)), NIMBLE_PROPERTY::NOTIFY);
  const uint8_t fingerLocation = 3;  // Body Sensor Location: finger
  hrs->createCharacteristic(NimBLEUUID(uint16_t(0x2A38)), NIMBLE_PROPERTY::READ)->setValue(&fingerLocation, 1);

  NimBLEService* dis = server->createService(NimBLEUUID(uint16_t(0x180A)));
  dis->createCharacteristic(NimBLEUUID(uint16_t(0x2A24)), NIMBLE_PROPERTY::READ)->setValue("CARDio Rev 3.0");
  dis->createCharacteristic(NimBLEUUID(uint16_t(0x2A26)), NIMBLE_PROPERTY::READ)->setValue(cfg::kFirmwareVersion);

  NimBLEService* cardio = server->createService(kServiceUuid);
  telemetry = cardio->createCharacteristic(kTelemetryUuid, NIMBLE_PROPERTY::NOTIFY);
  NimBLECharacteristic* command =
      cardio->createCharacteristic(kCommandUuid, NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR);
  command->setCallbacks(&commandCallbacks);

  server->start();

  // The advert carries the CARDio service (what the app scans for); the name
  // and the heart-rate service go in the scan response, which has room for them.
  NimBLEAdvertising* adv = NimBLEDevice::getAdvertising();
  NimBLEAdvertisementData advData, scanData;
  advData.setFlags(BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP);
  advData.setCompleteServices(NimBLEUUID(kServiceUuid));
  scanData.setName(deviceName.c_str());
  scanData.setCompleteServices16({NimBLEUUID(uint16_t(0x180D))});
  adv->setAdvertisementData(advData);
  adv->setScanResponseData(scanData);
  adv->start();
}

void service(uint32_t) {
  if (wantParams.exchange(false)) {
    const uint16_t h = connHandle;
    // 15-30 ms interval, no latency, 4 s supervision timeout (within Apple's rules).
    if (h != BLE_HS_CONN_HANDLE_NONE) server->updateConnParams(h, 12, 24, 0, 400);
  }
}

bool streaming() { return server && server->getConnectedCount() > 0; }

void send(const Frame& f) {
  if (!streaming()) return;

  // Telemetry, little-endian. Wave samples that don't fit the link's MTU are
  // dropped (iOS negotiates ~185 bytes, so in practice they all fit).
  uint8_t buf[kTelemetryHeader + 2 * 64];
  const size_t room = std::min(sizeof(buf), size_t(mtu.load()) - 3);
  const int count = std::max(0, std::min(f.waveCount, int((room - kTelemetryHeader) / 2)));
  buf[0] = kTelemetryVersion;
  buf[1] = uint8_t(f.state);
  buf[2] = uint8_t((f.finger ? 0x01 : 0) | (f.locked ? 0x02 : 0));
  buf[3] = seq++;
  buf[4] = uint8_t(f.ms);
  buf[5] = uint8_t(f.ms >> 8);
  buf[6] = uint8_t(f.ms >> 16);
  buf[7] = uint8_t(f.ms >> 24);
  putU16(buf + 8, scaled(f.bpm, 10));
  putU16(buf + 10, scaled(f.spo2, 10));
  putU16(buf + 12, scaled(f.perfusion, 100));
  putU16(buf + 14, scaled(f.ibiMs, 1));
  buf[16] = uint8_t(std::min(100L, long(scaled(f.progress, 100))));
  buf[17] = uint8_t(count);
  // The newest samples matter most when some have to go.
  const int16_t* wave = f.wave + (f.waveCount - count);
  for (int i = 0; i < count; ++i) {
    buf[kTelemetryHeader + 2 * i] = uint8_t(wave[i]);
    buf[kTelemetryHeader + 2 * i + 1] = uint8_t(uint16_t(wave[i]) >> 8);
  }
  telemetry->notify(buf, kTelemetryHeader + 2 * count);

  if (f.ibiMs > 0 || f.ms - lastHeartRate >= 1000) {
    lastHeartRate = f.ms;
    sendHeartRate(f);
  }
}

bool pollCommand(Command* out) { return commandQueue && xQueueReceive(commandQueue, out, 0) == pdTRUE; }

void describe(char* buf, size_t len) {
  if (streaming()) {
    snprintf(buf, len, "ble: \"%s\" connected to a phone (mtu %u)", deviceName.c_str(), unsigned(mtu.load()));
  } else {
    snprintf(buf, len, "ble: advertising as \"%s\", waiting for the app", deviceName.c_str());
  }
}

}  // namespace ble
