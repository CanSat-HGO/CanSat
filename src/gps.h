#pragma once
#include <Arduino.h>

struct GpsData {
  bool   present;    // ueberhaupt NMEA-Daten vom Modul empfangen
  bool   fix;        // gueltige Position
  double lat, lon;   // Grad
  float  altM;       // Hoehe ueber NN laut GPS
  float  speedKmh;
  uint8_t sats;
  char   utc[32];    // "2026-11-26T14:03:05Z" oder "" ohne Zeit
  uint8_t inView;    // Satelliten in Sicht (GSV), auch ohne Fix
  uint8_t bestSnr;   // staerkstes Signal in dB-Hz (0 = keins; fuer einen Fix braucht es ~30+)
  uint32_t badChecksum; // NMEA-Saetze mit Pruefsummenfehler (Verkabelung/Baudrate)
};

void gpsBegin();
void gpsPoll();      // so oft wie moeglich aufrufen (liest Serial1)
GpsData gpsGet();
void gpsSetEcho(bool on);  // rohe NMEA-Saetze im seriellen Monitor zeigen
bool gpsEcho();
