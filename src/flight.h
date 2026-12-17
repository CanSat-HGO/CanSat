#pragma once
#include <Arduino.h>
#include "sensor.h"

// Flugphase aus dem Luftdruck (Start- und Landeerkennung, siehe RECOVERY_* in config.h).
// Bei Landung oder nach der Notfall-Zeit wird der Bergungspiepser eingeschaltet.
enum FlightPhase : uint8_t { PHASE_GROUND, PHASE_FLIGHT, PHASE_LANDED };

void flightUpdate(const SensorData &sd);  // nach jeder Druckmessung aufrufen
FlightPhase flightPhase();
const char *flightPhaseName();
