#pragma once
#include <Arduino.h>

// Bluetooth LE link to the CARDio Companion phone app.
//
// The card advertises as "CARDio-XXXX" (XXXX = last two bytes of its MAC) and
// serves three GATT services:
//
//   Heart Rate (0x180D)          standard: BPM, sensor contact and beat-to-beat
//                                intervals, so any heart-rate app can read it.
//   Device Information (0x180A)  model and firmware version.
//   CARDio (49d50001-...)        telemetry notifications (state, BPM, SpO2,
//                                pulse wave) and a command characteristic.
//
// The byte layouts are in firmware/README.md. One phone at a time; the card
// advertises again as soon as it disconnects.
//
// The BLE stack runs on its own task, so commands are queued and handed to the
// main loop through pollCommand(). Everything else is called from the main loop.
namespace ble {

// Must match the app (CardProtocol.swift).
enum class State : uint8_t { Boot = 0, Idle, Acquiring, Live, Readout, Parked, Error, Demo };

struct Command {
  enum class Type : uint8_t { Demo, Readout, Reboot };
  Type type;
  float value;
};

// One telemetry frame: everything the app needs to draw the current moment.
struct Frame {
  uint32_t ms;         // millis() when the frame was built
  State state;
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

// True once a phone is connected and has subscribed to telemetry or heart rate.
bool streaming();
void send(const Frame& frame);
bool pollCommand(Command* out);

// One-line human-readable link status, for the serial `ble` command.
void describe(char* buf, size_t len);

}  // namespace ble
