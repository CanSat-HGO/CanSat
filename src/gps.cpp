#include "gps.h"
#include "config.h"
#include <TinyGPSPlus.h>

static TinyGPSPlus gps;
static bool echo = false;
// Satelliten in Sicht und Signalstaerken aus den GSV-Saetzen ($GPGSV, bis 4 Satelliten je Satz)
static TinyGPSCustom gsvInView(gps, "GPGSV", 3);
static TinyGPSCustom gsvMsgNum(gps, "GPGSV", 2);
static TinyGPSCustom gsvSnr[4] = {TinyGPSCustom(gps, "GPGSV", 7), TinyGPSCustom(gps, "GPGSV", 11),
                                  TinyGPSCustom(gps, "GPGSV", 15), TinyGPSCustom(gps, "GPGSV", 19)};
static uint8_t snrCycleMax = 0, bestSnr = 0;
static uint32_t snrAt = 0;

static void updateSnr() {
  if (!gsvMsgNum.isUpdated()) return;
  if (atoi(gsvMsgNum.value()) == 1) {   // neuer GSV-Durchlauf: Maximum des letzten uebernehmen
    bestSnr = snrCycleMax;
    snrCycleMax = 0;
    snrAt = millis();
  }
  for (auto &f : gsvSnr) {
    const int v = atoi(f.value());
    if (v > snrCycleMax) snrCycleMax = v;
  }
}
// Serial1 hat nur 64 Byte Puffer; waehrend radio.transmit() (~100 ms) kommen
// bei 9600 Baud ~100 Byte an -> Puffer vergroessern, sonst gehen Saetze verloren.
static uint8_t rxBuf[1024];

void gpsBegin() {
  GPS_SERIAL.begin(GPS_BAUD);
  GPS_SERIAL.addMemoryForRead(rxBuf, sizeof(rxBuf));
}

void gpsPoll() {
  while (GPS_SERIAL.available()) {
    const char c = GPS_SERIAL.read();
    if (echo) Serial.write(c);
    if (gps.encode(c)) updateSnr();
  }
}

void gpsSetEcho(bool on) { echo = on; }
bool gpsEcho() { return echo; }

GpsData gpsGet() {
  GpsData d{};
  d.present = gps.charsProcessed() > 0;
  d.fix = gps.location.isValid() && gps.location.age() < 3000;
  d.lat = gps.location.lat();
  d.lon = gps.location.lng();
  d.altM = gps.altitude.isValid() ? gps.altitude.meters() : NAN;
  d.speedKmh = gps.speed.isValid() ? gps.speed.kmph() : NAN;
  d.sats = gps.satellites.isValid() ? gps.satellites.value() : 0;
  d.inView = gsvInView.isValid() ? atoi(gsvInView.value()) : 0;
  d.bestSnr = millis() - snrAt < 5000 ? (bestSnr > snrCycleMax ? bestSnr : snrCycleMax) : 0;
  d.badChecksum = gps.failedChecksum();
  if (gps.date.isValid() && gps.time.isValid() && gps.date.year() > 2000) {
    snprintf(d.utc, sizeof(d.utc), "%04u-%02u-%02uT%02u:%02u:%02uZ",
             gps.date.year(), gps.date.month(), gps.date.day(),
             gps.time.hour(), gps.time.minute(), gps.time.second());
  }
  return d;
}
