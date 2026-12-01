#pragma once
#include <Arduino.h>

// Wi-Fi link to the CARDio Companion phone app.
//
// The card always ends up reachable one of two ways:
//
//   Station       joined to a saved Wi-Fi network. The app finds it with
//                 Bonjour (service _cardio._tcp).
//   Access point  no saved network, or it can't be reached: the card hosts
//                 its own network "CARDio-XXXX" and sits at 192.168.4.1.
//
// Either way it serves a WebSocket at ws://<card>/ws that streams JSON
// telemetry (see firmware/README.md for the protocol) and accepts commands.
//
// Everything here is non-blocking; call service() from loop(). The web server
// runs on its own task, so commands are queued and handed to the main loop
// through pollCommand().
namespace net {

struct Command {
  enum class Type : uint8_t { Demo, Readout, Reboot };
  Type type;
  float value;
};

// One telemetry frame: everything the app needs to draw the current moment.
struct Frame {
  uint32_t ms;         // millis() when the frame was built
  const char* state;   // boot / idle / acquiring / live / readout / parked / error / demo
  bool finger;
  bool locked;         // heart rate is trusted
  float bpm;           // 0 if unknown
  float spo2;          // percent, 0 if unknown
  float perfusion;     // pulse size as % of the steady IR level
  float progress;      // 0..1 towards a heart-rate lock
  float ibiMs;         // > 0 if a heartbeat was detected in this frame
  const int16_t* wave; // filtered pulse wave samples since the last frame (100 Hz)
  int waveCount;
};

void begin();
void service(uint32_t now);

int clients();
void send(const Frame& frame);
bool pollCommand(Command* out);

// Save credentials and try to join the network (falls back to the access
// point if it can't). Safe to call from the main loop only.
void setCredentials(const String& ssid, const String& password);
void forgetCredentials();

// One-line human-readable link status, for the serial `wifi` command.
void describe(char* buf, size_t len);

}  // namespace net
