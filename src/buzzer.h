#pragma once
#include <Arduino.h>

// Aktiver Buzzer an PIN_BUZZER: Startton nach dem Einschalten und Bergungspiepser nach der Landung.
void buzzerBegin();
void buzzerStartupSound(bool allOk);               // blockiert ~1,5 s (nur in setup)
void buzzerSetRecovery(bool on, const char *why);  // Bergungspiepser an/aus
bool buzzerRecoveryOn();
void buzzerUpdate();                               // in loop() aufrufen (Piepsmuster)
