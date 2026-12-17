#include "flight.h"
#include "config.h"
#include "buzzer.h"

static const char *const PHASE_NAMES[] = {"am Boden", "im Flug", "gelandet"};
static FlightPhase phase = PHASE_GROUND;

FlightPhase flightPhase() { return phase; }
const char *flightPhaseName() { return PHASE_NAMES[phase]; }

// Hoehe ueber dem Einschaltort aus dem Luftdruck (barometrische Hoehenformel)
static float relHeightM(float p, float p0) { return 44330.0f * (1.0f - powf(p / p0, 0.1903f)); }

void flightUpdate(const SensorData &sd) {
  static float    p0 = NAN;          // Bodendruck beim Einschalten (Mittel der ersten Messungen)
  static uint8_t  p0Count = 0;
  static float    maxH = 0, stillRef = 0;
  static uint32_t stillSince = 0, launchedAt = 0;
  if (!RECOVERY_ENABLED || !sd.valid) return;
  if (p0Count < 20) {                // ~2 s mitteln, bevor ausgewertet wird
    p0 = p0Count == 0 ? sd.pressureHpa : (p0 * p0Count + sd.pressureHpa) / (p0Count + 1);
    p0Count++;
    return;
  }
  const float h = relHeightM(sd.pressureHpa, p0);
  const uint32_t now = millis();
  switch (phase) {
    case PHASE_GROUND:
      if (h > RECOVERY_LAUNCH_M) {
        phase = PHASE_FLIGHT;
        launchedAt = now;
        maxH = h;
        stillRef = h;
        stillSince = now;
        Serial.printf("[BERGUNG] Start erkannt (%.0f m ueber Einschaltort)\n", h);
      }
      break;
    case PHASE_FLIGHT:
      if (h > maxH) maxH = h;
      if (fabsf(h - stillRef) > RECOVERY_STILL_M) { stillRef = h; stillSince = now; }
      if (h < maxH - RECOVERY_LAUNCH_M && now - stillSince >= RECOVERY_STILL_MS) {
        phase = PHASE_LANDED;
        Serial.printf("[BERGUNG] Landung erkannt (Gipfel %.0f m, jetzt %.0f m)\n", maxH, h);
        buzzerSetRecovery(true, "Landung");
      } else if (now - launchedAt >= RECOVERY_FAILSAFE_MS) {
        phase = PHASE_LANDED;
        buzzerSetRecovery(true, "Notfall-Zeit nach dem Start abgelaufen");
      }
      break;
    case PHASE_LANDED:
      break;
  }
}
