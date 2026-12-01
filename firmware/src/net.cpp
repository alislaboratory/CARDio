#include "net.h"

#include <ArduinoJson.h>
#include <ESPAsyncWebServer.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <WiFi.h>

#include <atomic>

#include "config.h"

namespace net {
namespace {

enum class Link : uint8_t { Off, Connecting, Station, AccessPoint };

AsyncWebServer server(80);
AsyncWebSocket ws("/ws");
QueueHandle_t commandQueue = nullptr;

Link link = Link::Off;
bool apUp = false;
bool mdnsUp = false;
uint32_t linkSince = 0;       // when the current link state began
uint32_t lostSince = 0;       // station: when the connection dropped (0 = fine)
uint32_t apStopAt = 0;        // provisioning: when to shut the access point (0 = no)
uint32_t lastInfo = 0, lastCleanup = 0;
bool provisioning = false;    // the app just sent credentials and is waiting to hear how it went

String deviceName;            // "CARDio-A1B2": AP name, shown in the app
String hostName;              // "cardio-a1b2": mDNS / DHCP host name
String ssid, password;        // network to join ("" = none)
// New credentials are on trial until they work: only then are they saved, and
// if they don't, the previous ones come back. A typo can't strand the card.
bool onTrial = false;
String previousSsid, previousPassword;

// Credentials arriving from the app land here (web server task) and are picked
// up by service() (main loop), so Wi-Fi is only ever driven from one task.
portMUX_TYPE pendingMux = portMUX_INITIALIZER_UNLOCKED;
std::atomic<uint8_t> pendingWifi{0};  // 0 none, 1 set, 2 forget
char pendingSsid[33];
char pendingPassword[65];

const char* linkName() {
  switch (link) {
    case Link::Station: return "station";
    case Link::AccessPoint: return "ap";
    case Link::Connecting: return "connecting";
    default: return "off";
  }
}

IPAddress currentIp() { return link == Link::Station ? WiFi.localIP() : WiFi.softAPIP(); }

// --- messages ----------------------------------------------------------------

String infoJson(const char* type) {
  JsonDocument doc;
  doc["t"] = type;
  doc["fw"] = cfg::kFirmwareVersion;
  doc["name"] = deviceName;
  doc["host"] = hostName;
  doc["link"] = linkName();
  doc["ssid"] = link == Link::Station ? ssid : deviceName;
  doc["saved"] = ssid;
  doc["ip"] = currentIp().toString();
  doc["rssi"] = link == Link::Station ? WiFi.RSSI() : 0;
  doc["rate"] = 100;
  doc["up"] = millis() / 1000;
  String out;
  serializeJson(doc, out);
  return out;
}

void sendWifiResult(bool ok, const char* reason) {
  JsonDocument doc;
  doc["t"] = "wifi";
  doc["ok"] = ok;
  doc["ssid"] = ssid;
  if (ok) doc["ip"] = WiFi.localIP().toString();
  if (reason) doc["reason"] = reason;
  String out;
  serializeJson(doc, out);
  ws.textAll(out);
}

// --- incoming ----------------------------------------------------------------

void queueCommand(Command::Type type, float value) {
  const Command c{type, value};
  xQueueSend(commandQueue, &c, 0);
}

// Runs on the web server task.
void handleMessage(const uint8_t* data, size_t len) {
  JsonDocument doc;
  if (deserializeJson(doc, data, len)) return;
  const char* cmd = doc["cmd"] | "";

  if (!strcmp(cmd, "demo")) {
    queueCommand(Command::Type::Demo, doc["bpm"] | 0.0f);
  } else if (!strcmp(cmd, "readout")) {
    queueCommand(Command::Type::Readout, doc["bpm"] | 0.0f);
  } else if (!strcmp(cmd, "reboot")) {
    queueCommand(Command::Type::Reboot, 0);
  } else if (!strcmp(cmd, "wifi")) {
    const char* newSsid = doc["ssid"] | "";
    const char* newPassword = doc["pass"] | "";
    if (!newSsid[0] || strlen(newSsid) > 32 || strlen(newPassword) > 64) return;
    portENTER_CRITICAL(&pendingMux);
    strlcpy(pendingSsid, newSsid, sizeof(pendingSsid));
    strlcpy(pendingPassword, newPassword, sizeof(pendingPassword));
    portEXIT_CRITICAL(&pendingMux);
    pendingWifi = 1;
  } else if (!strcmp(cmd, "forget")) {
    pendingWifi = 2;
  }
}

void onWsEvent(AsyncWebSocket*, AsyncWebSocketClient* client, AwsEventType type, void* arg,
               uint8_t* data, size_t len) {
  if (type == WS_EVT_CONNECT) {
    client->text(infoJson("hello"));
  } else if (type == WS_EVT_DATA) {
    const AwsFrameInfo* info = static_cast<AwsFrameInfo*>(arg);
    // Commands are tiny: only whole, single-frame text messages are accepted.
    if (info->final && info->index == 0 && info->len == len && info->opcode == WS_TEXT) {
      handleMessage(data, len);
    }
  }
}

// --- link management ---------------------------------------------------------

void startMdns() {
  if (mdnsUp) return;
  if (!MDNS.begin(hostName.c_str())) return;
  MDNS.addService("cardio", "tcp", 80);
  MDNS.addServiceTxt("cardio", "tcp", "name", deviceName.c_str());
  MDNS.addServiceTxt("cardio", "tcp", "fw", cfg::kFirmwareVersion);
  mdnsUp = true;
}

void startAccessPoint(uint32_t now) {
  WiFi.mode(WIFI_AP);  // an access point that is already up survives the mode change
  if (!apUp) {
    WiFi.softAP(deviceName.c_str(), cfg::kApPassword);
    apUp = true;
  }
  WiFi.setTxPower(CARDIO_WIFI_TX_POWER);
  startMdns();
  link = Link::AccessPoint;
  linkSince = now;
}

// keepAp: stay reachable on the access point while trying (the app is on it,
// waiting to hear whether the new credentials work).
void startStation(uint32_t now, bool keepAp) {
  WiFi.setHostname(hostName.c_str());  // only takes effect if set before the mode
  WiFi.mode(keepAp && apUp ? WIFI_AP_STA : WIFI_STA);
  if (!(keepAp && apUp)) apUp = false;
  WiFi.setAutoReconnect(true);
  WiFi.begin(ssid.c_str(), password.c_str());
  WiFi.setSleep(false);  // modem sleep adds 100+ ms of jitter to the stream
  WiFi.setTxPower(CARDIO_WIFI_TX_POWER);
  link = Link::Connecting;
  linkSince = now;
  lostSince = 0;
}

void stopAccessPoint() {
  if (!apUp) return;
  WiFi.softAPdisconnect(true);
  WiFi.mode(WIFI_STA);
  apUp = false;
}

void saveCredentials() {
  Preferences prefs;
  prefs.begin("cardio", false);
  prefs.putString("ssid", ssid);
  prefs.putString("pass", password);
  prefs.end();
}

void applyPending() {
  const uint8_t what = pendingWifi.exchange(0);
  if (what == 1) {
    portENTER_CRITICAL(&pendingMux);
    const String newSsid = pendingSsid, newPassword = pendingPassword;
    portEXIT_CRITICAL(&pendingMux);
    provisioning = ws.count() > 0;
    setCredentials(newSsid, newPassword);
  } else if (what == 2) {
    forgetCredentials();
  }
}

}  // namespace

void begin() {
  commandQueue = xQueueCreate(8, sizeof(Command));

  uint8_t mac[6];
  WiFi.macAddress(mac);
  char suffix[5];
  snprintf(suffix, sizeof(suffix), "%02X%02X", mac[4], mac[5]);
  deviceName = String("CARDio-") + suffix;
  hostName = deviceName;
  hostName.toLowerCase();

  Preferences prefs;
  prefs.begin("cardio", true);
  ssid = prefs.getString("ssid", "");
  password = prefs.getString("pass", "");
  prefs.end();

  WiFi.persistent(false);  // credentials live in our own NVS namespace

  ws.onEvent(onWsEvent);
  server.addHandler(&ws);
  server.on("/", HTTP_GET, [](AsyncWebServerRequest* request) {
    request->send(200, "text/plain", "CARDio is online. Open the CARDio Companion app to see your heart rate.\n");
  });
  server.on("/api/status", HTTP_GET, [](AsyncWebServerRequest* request) {
    request->send(200, "application/json", infoJson("status"));
  });

  const uint32_t now = millis();
  if (ssid.length() > 0) startStation(now, false);
  else startAccessPoint(now);
  server.begin();
}

void service(uint32_t now) {
  applyPending();

  switch (link) {
    case Link::Connecting:
      if (WiFi.status() == WL_CONNECTED) {
        link = Link::Station;
        linkSince = now;
        startMdns();
        if (onTrial) {
          onTrial = false;
          saveCredentials();
        }
        if (provisioning) {
          sendWifiResult(true, nullptr);
          apStopAt = now + cfg::kApLingerMs;  // give the app a moment to read the reply
          provisioning = false;
        }
      } else if (now - linkSince >= cfg::kStaConnectTimeoutMs) {
        WiFi.disconnect();
        const bool tellApp = provisioning;
        startAccessPoint(now);
        if (tellApp) sendWifiResult(false, "could not join the network");
        if (onTrial) {
          onTrial = false;
          ssid = previousSsid;
          password = previousPassword;
        }
        provisioning = false;
      }
      break;

    case Link::Station:
      if (WiFi.status() == WL_CONNECTED) {
        lostSince = 0;
      } else if (lostSince == 0) {
        lostSince = now;
      } else if (now - lostSince >= cfg::kStaLostMs) {
        // The network has gone (card taken somewhere else): become an access
        // point so the app can still reach it.
        WiFi.disconnect();
        startAccessPoint(now);
      }
      break;

    case Link::AccessPoint:
      // Back in range of the saved network? Only look when nobody is using
      // the access point, because trying drops it for a few seconds.
      if (ssid.length() > 0 && now - linkSince >= cfg::kStaRetryMs && WiFi.softAPgetStationNum() == 0) {
        startStation(now, false);
      }
      break;

    case Link::Off:
      break;
  }

  if (apStopAt != 0 && int32_t(now - apStopAt) >= 0) {
    apStopAt = 0;
    if (link == Link::Station) stopAccessPoint();
  }

  if (now - lastCleanup >= 1000) {
    lastCleanup = now;
    ws.cleanupClients();
  }
  if (now - lastInfo >= 5000) {
    lastInfo = now;
    if (ws.count() > 0 && ws.availableForWriteAll()) ws.textAll(infoJson("info"));
  }
}

int clients() { return int(ws.count()); }

void send(const Frame& f) {
  // Drop the frame rather than queue it if a client is slow: stale telemetry
  // is worthless and the queue would only grow.
  if (ws.count() == 0 || !ws.availableForWriteAll()) return;

  char buf[420];
  int n = snprintf(buf, sizeof(buf),
                   "{\"t\":\"d\",\"ms\":%lu,\"st\":\"%s\",\"f\":%d,\"lk\":%d,\"bpm\":%.1f,\"spo2\":%.1f,"
                   "\"pi\":%.2f,\"pr\":%.2f,\"ibi\":%.0f,\"w\":[",
                   (unsigned long)f.ms, f.state, f.finger ? 1 : 0, f.locked ? 1 : 0, f.bpm, f.spo2,
                   f.perfusion, f.progress, f.ibiMs);
  for (int i = 0; i < f.waveCount && n < int(sizeof(buf)) - 12; ++i) {
    n += snprintf(buf + n, sizeof(buf) - n, i ? ",%d" : "%d", int(f.wave[i]));
  }
  n += snprintf(buf + n, sizeof(buf) - n, "]}");
  ws.textAll(buf, size_t(n));
}

bool pollCommand(Command* out) { return commandQueue && xQueueReceive(commandQueue, out, 0) == pdTRUE; }

void setCredentials(const String& newSsid, const String& newPassword) {
  if (!onTrial) {
    previousSsid = ssid;
    previousPassword = password;
  }
  onTrial = true;
  ssid = newSsid;
  password = newPassword;
  startStation(millis(), provisioning);
}

void forgetCredentials() {
  ssid = "";
  password = "";
  onTrial = false;
  saveCredentials();
  provisioning = false;
  WiFi.disconnect();
  startAccessPoint(millis());
}

void describe(char* buf, size_t len) {
  switch (link) {
    case Link::Station:
      snprintf(buf, len, "wifi: joined \"%s\" as %s.local, ip %s, rssi %d dBm, %d app client(s)", ssid.c_str(),
               hostName.c_str(), WiFi.localIP().toString().c_str(), int(WiFi.RSSI()), clients());
      break;
    case Link::AccessPoint:
      snprintf(buf, len, "wifi: access point \"%s\" (password %s), ip %s, %d app client(s)%s", deviceName.c_str(),
               cfg::kApPassword, WiFi.softAPIP().toString().c_str(), clients(),
               ssid.length() ? ", saved network out of reach" : "");
      break;
    case Link::Connecting:
      snprintf(buf, len, "wifi: joining \"%s\"...", ssid.c_str());
      break;
    default:
      snprintf(buf, len, "wifi: off");
  }
}

}  // namespace net
