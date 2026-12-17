#include "buzzer.h"
#include "config.h"

static bool     recoveryBeep = false;   // Bergungspiepen an (Landung, Notfall oder von Hand)
static uint32_t recoveryStart = 0;

static bool recoveryPatternOn() {
  if (!recoveryBeep) return false;
  return (millis() - recoveryStart) % (RECOVERY_BEEP_ON_MS + RECOVERY_BEEP_OFF_MS) < RECOVERY_BEEP_ON_MS;
}

void buzzerBegin() {
  pinMode(PIN_BUZZER, OUTPUT);
  digitalWriteFast(PIN_BUZZER, LOW);
}

void buzzerSetRecovery(bool on, const char *why) {
  if (on == recoveryBeep) return;
  recoveryBeep = on;
  recoveryStart = millis();
  Serial.printf("[BERGUNG] Piepser %s (%s)\n", on ? "AN" : "aus", why);
}

bool buzzerRecoveryOn() { return recoveryBeep; }

void buzzerUpdate() { digitalWriteFast(PIN_BUZZER, recoveryPatternOn() ? HIGH : LOW); }

// Startton: Liste aus {an, aus} in ms, blockiert kurz (nur in setup benutzt)
static void playPattern(const uint16_t (*steps)[2], size_t n) {
  for (size_t i = 0; i < n; i++) {
    digitalWriteFast(PIN_BUZZER, HIGH);
    delay(steps[i][0]);
    digitalWriteFast(PIN_BUZZER, LOW);
    delay(steps[i][1]);
  }
}

// Toene mit Rechteck-Signal (tone). Sauber klingt das nur mit einem passiven Buzzer; ein aktiver
// Buzzer hat seine eigene Tonhoehe, die Toene klingen dann rauer, steigen aber trotzdem hoerbar an.
static void playNotes(const uint16_t (*notes)[2], size_t n) {
  for (size_t i = 0; i < n; i++) {
    if (notes[i][0]) tone(PIN_BUZZER, notes[i][0]);
    delay(notes[i][1]);
    noTone(PIN_BUZZER);
    digitalWriteFast(PIN_BUZZER, LOW);
    delay(25);
  }
}

void buzzerStartupSound(bool allOk) {
  if (!STARTUP_SOUND) return;
  // wie ein Drohnen-ESC: drei aufsteigende Toene (Einschalten), Pause, dann zwei Toene "bereit"
  // {Frequenz Hz, Dauer ms}; Frequenz 0 = Pause
  static const uint16_t ready[][2] = {{1568, 160}, {1760, 160}, {1976, 160},   // G6 A6 H6
                                      {0, 350},
                                      {1568, 120}, {2349, 300}};               // G6 D7
  static const uint16_t warn[][2]  = {{400, 200}, {400, 200}, {400, 0}};
  playNotes(ready, 6);
  if (!allOk) {
    delay(500);
    playPattern(warn, 3);
  }
}
