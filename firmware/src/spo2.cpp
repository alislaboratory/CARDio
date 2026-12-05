#include "spo2.h"

#include <math.h>
#include <string.h>

namespace {

constexpr float kDcAlpha = 0.005f;        // ~2 s time constant at 100 Hz
constexpr float kMinPerfusion = 2e-4f;    // AC rms / DC below this is noise
constexpr float kMinRatio = 0.25f;        // R outside this range isn't a finger
constexpr float kMaxRatio = 1.45f;
constexpr float kMinSpo2 = 70.0f;         // the curve is meaningless below this
constexpr float kSmoothing = 0.25f;
constexpr int kBadUpdatesBeforeInvalid = 4;  // 2 s of bad signal drops the reading

}  // namespace

void Spo2Estimator::begin(float sampleRateHz) {
  hpRed_ = hpIr_ = Biquad::highpass(sampleRateHz, 0.5f, 0.7071f);
  lpRed_ = lpIr_ = Biquad::lowpass(sampleRateHz, 4.0f, 0.7071f);
}

void Spo2Estimator::prime(float red, float ir) {
  hpRed_.prime(red);
  lpRed_.prime(hpRed_.process(red));
  hpIr_.prime(ir);
  lpIr_.prime(hpIr_.process(ir));
  dcRed_ = red;
  dcIr_ = ir;
  memset(acRed2_, 0, sizeof(acRed2_));
  memset(acIr2_, 0, sizeof(acIr2_));
  pos_ = fill_ = sinceUpdate_ = badUpdates_ = 0;
  valid_ = false;
  spo2_ = ratio_ = 0;
}

void Spo2Estimator::process(float red, float ir) {
  dcRed_ += (red - dcRed_) * kDcAlpha;
  dcIr_ += (ir - dcIr_) * kDcAlpha;

  const float acRed = lpRed_.process(hpRed_.process(red));
  const float acIr = lpIr_.process(hpIr_.process(ir));
  acRed2_[pos_] = acRed * acRed;
  acIr2_[pos_] = acIr * acIr;
  pos_ = (pos_ + 1) % kWindow;
  if (fill_ < kWindow) ++fill_;

  if (++sinceUpdate_ >= kUpdateEvery && fill_ >= kMinFill) {
    sinceUpdate_ = 0;
    update();
  }
}

void Spo2Estimator::update() {
  // Summed from scratch each time (400 adds, twice a second) so rounding
  // errors can't build up the way they would in a running sum.
  double sumRed = 0, sumIr = 0;
  for (int i = 0; i < fill_; ++i) {
    sumRed += acRed2_[i];
    sumIr += acIr2_[i];
  }
  const float rmsRed = sqrtf(float(sumRed / fill_));
  const float rmsIr = sqrtf(float(sumIr / fill_));

  bool ok = dcRed_ > 1 && dcIr_ > 1 && rmsIr > kMinPerfusion * dcIr_ && rmsRed > kMinPerfusion * dcRed_;
  float r = 0, value = 0;
  if (ok) {
    r = (rmsRed / dcRed_) / (rmsIr / dcIr_);
    value = -45.060f * r * r + 30.354f * r + 94.845f;
    ok = r >= kMinRatio && r <= kMaxRatio && value >= kMinSpo2;
  }

  if (!ok) {
    if (++badUpdates_ >= kBadUpdatesBeforeInvalid) valid_ = false;
    return;
  }
  badUpdates_ = 0;
  if (value > 100.0f) value = 100.0f;
  ratio_ = r;
  spo2_ = valid_ ? spo2_ + kSmoothing * (value - spo2_) : value;
  valid_ = true;
}
