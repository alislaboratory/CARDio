#pragma once
#include <stdint.h>

#include "pulse.h"

// Blood-oxygen estimate from the red and IR photoplethysmograms.
//
// Oxygenated blood absorbs less red and more IR than deoxygenated blood, so
// the size of the pulse in each channel (relative to its steady level) says
// how saturated the blood is:
//
//   R = (AC_red / DC_red) / (AC_ir / DC_ir)        "ratio of ratios"
//   SpO2 = -45.060 R^2 + 30.354 R + 94.845          (Maxim's MAX30102 curve)
//
// AC is the RMS of the 0.5-4 Hz band over the last 4 s; DC is the slow level.
// R doesn't depend on the LED currents, so both can be auto-gained freely.
//
// The curve is Maxim's reference calibration, not one measured on this board:
// treat the number as indicative, never as a medical reading.
class Spo2Estimator {
 public:
  void begin(float sampleRateHz);

  // Settle the filters on the current levels and forget the history (finger
  // landing, LED current change).
  void prime(float red, float ir);

  // Feed one sample pair.
  void process(float red, float ir);

  bool valid() const { return valid_; }
  float spo2() const { return spo2_; }    // percent, smoothed
  float ratio() const { return ratio_; }  // R

 private:
  static constexpr int kWindow = 400;        // 4 s at 100 Hz
  static constexpr int kMinFill = 300;       // need 3 s before the first estimate
  static constexpr int kUpdateEvery = 50;    // re-estimate twice a second

  void update();

  Biquad hpRed_, lpRed_, hpIr_, lpIr_;
  float dcRed_ = 0, dcIr_ = 0;
  float acRed2_[kWindow] = {};
  float acIr2_[kWindow] = {};
  int pos_ = 0, fill_ = 0, sinceUpdate_ = 0;
  int badUpdates_ = 0;

  bool valid_ = false;
  float spo2_ = 0, ratio_ = 0;
};
