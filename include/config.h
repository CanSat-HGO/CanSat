#pragma once

// ---------------------------------------------------------------------------
// Pins: Teensy 4.1 <-> RFM95W (Hardware-SPI)
//   RFM95W  -> Teensy
//   3.3V    -> 3.3V   (NICHT 5V/VIN)
//   GND     -> GND
//   SCK     -> 13
//   MISO    -> 12
//   MOSI    -> 11
//   NSS/CS  -> 10
//   RESET   -> 9
//   DIO0/G0 -> 2
// ---------------------------------------------------------------------------
#define PIN_LORA_CS    10
#define PIN_LORA_DIO0  2
#define PIN_LORA_RST   9

// ---------------------------------------------------------------------------
// Funkparameter: muessen EXAKT zum Waveshare USB-TO-LoRa-HF passen
// (Waveshare-Defaults: SF7, BW125, CR4/5)
// ---------------------------------------------------------------------------
// Waveshare: Frequenz = 850 + Kanal (MHz), Kanal 0-80 (AT+TXCH / AT+RXCH).
// Default-Kanal 18 -> 868.0 MHz
#define LORA_FREQ_MHZ   868.0f
#define LORA_BW_KHZ     125.0f
#define LORA_SF         10       // groesster SF fuer 1 Paket/s (SF11/12 dauern > 1 s); die Bodenstation stellt den Stick passend ein
#define LORA_CR         5        // 5 = 4/5
#define LORA_SYNC_WORD  0x12     // private LoRa (SX1262: 0x1424)
#define LORA_POWER_DBM  14       // DE 868,0-868,6 MHz: max. 25 mW ERP (~14 dBm); RFM95 kann 20 dBm, das ist hier nicht erlaubt
#define LORA_PREAMBLE   8

// ---------------------------------------------------------------------------
// Sendetakt: ein Datenpaket pro TX_INTERVAL_MS, dazwischen Empfang von Befehlen
// ---------------------------------------------------------------------------
#define TX_INTERVAL_MS    1000   // SF10: ein Paket dauert 0,4-0,74 s (ohne/mit GPS) -> passt in 1 s
// Sendezeit pro Paket (Bytes inkl. 4 Byte Header):  SF9 0,3-0,4 s | SF10 0,4-0,74 s | SF11 0,9-1,6 s | SF12 1,6-3 s
// ACHTUNG Duty-Cycle: 868,0-868,6 MHz erlaubt 1 % Sendezeit. SF10 jede Sekunde sind ~40-74 %
// -> nur fuer kurze Tests/Fluege.

// Funk-Nachricht (CSV, eine Zeile pro Paket, leere Felder = kein Wert):
//   Zaehler,ms,Temp_C,Druck_hPa,Feuchte_%,Hoehe_m,Lat,Lon,GPS_Hoehe_m,Sats,Freq_Hz
// Die SD-Karte bekommt mehr Spalten und ~21 Zeilen/s (siehe sdlog.cpp).

// ---------------------------------------------------------------------------
// GY-BME280 / GY-BMP280 (I2C)
//   VCC -> 3.3V, GND -> GND, SCL -> 19, SDA -> 18
// ---------------------------------------------------------------------------
#define SENSOR_INTERVAL_MS 100   // Luftdruck/Temperatur 10x pro Sekunde lesen
// Standardwert fuer den Luftdruck auf Meereshoehe (QNH / "relativer Luftdruck NHN").
// Wird ueberschrieben, sobald die Bodenstation per Funk "QNH=<hPa>" schickt;
// der empfangene Wert bleibt im EEPROM gespeichert.
#define SEA_LEVEL_HPA     1013.25f

// Optionale Bytes, die vor jede Nachricht gesetzt werden (z.B. Adress-Header,
// falls der Waveshare-Stick so etwas erwartet). Leer lassen = rohes LoRa.
// Waveshare USB-TO-LoRa-HF (FW 1.2, NETID 0, ADDR 0, Stream-Modus) sendet
// selbst 00 00 00 11 vor die Nutzdaten (per RX-Mitschnitt ermittelt).
#define TX_HEADER_BYTES   {0x00, 0x00, 0x00, 0x11}

// ---------------------------------------------------------------------------
// GPS an Serial1: GPS TX -> Pin 0 (RX1), GPS RX -> Pin 1 (TX1)
//   aktuell: GY-GPS6MV2 (u-blox NEO-6M), 9600 Baud
//   geplant: SparkFun SAM-M10Q (nur 3,3 V, ab Werk vermutlich 38400 Baud) -> GPS_BAUD dann anpassen
// ---------------------------------------------------------------------------
#define GPS_SERIAL  Serial1
#define GPS_BAUD    9600

// ---------------------------------------------------------------------------
// ICS-43434 I2S-Mikrofon
//   3V3 -> 3.3V, GND -> GND, BCLK -> 21, WS -> 20, DOUT -> 8, SEL -> GND
// FFT: 44100 Hz / 2048 Punkte -> 21,5 Hz Aufloesung, ~21 Ergebnisse pro Sekunde
// ---------------------------------------------------------------------------
#define MIC_SAMPLE_RATE    44100
#define MIC_FFT_SIZE       2048     // Vielfaches von 128
#define MIC_MIN_FREQ_HZ    20.0f
#define MIC_MAX_FREQ_HZ    8000.0f
#define MIC_RMS_THRESHOLD  10.0f    // darunter gilt es als "still" -> keine Frequenz

// ---------------------------------------------------------------------------
// SD-Karte (eingebauter Slot des Teensy 4.1)
// Neue Datei flug_NNN.csv pro Start, eine Zeile pro FFT-Ergebnis (~21/s)
// ---------------------------------------------------------------------------
#define SD_FLUSH_MS  1000   // so oft wird wirklich auf die Karte geschrieben

// ---------------------------------------------------------------------------
// Buzzer (aktiv, ueber Transistor Q1): Startton und Bergungspiepser
// ---------------------------------------------------------------------------
#define PIN_BUZZER       4      // HIGH = Buzzer an

// --- Bergungspiepser ---------------------------------------------------------
// Die CanSat-Regeln der ESA empfehlen ein Bergungssystem (Piepser, Funkbake, GPS), schreiben aber
// keinen Ton und keinen Takt vor. Hier: nach der Landung laut im Takt piepsen, bis jemand die Dose findet.
// Erkannt wird die Landung am Luftdruck, bezogen auf den Druck beim Einschalten (unabhaengig vom QNH):
//   Start    = mehr als RECOVERY_LAUNCH_M ueber dem Einschaltort
//   Landung  = mindestens RECOVERY_LAUNCH_M unter der Gipfelhoehe UND RECOVERY_STILL_MS lang
//              innerhalb von +-RECOVERY_STILL_M (ein Drohnen-Schwebeflug in Abwurfhoehe loest nicht aus)
//   Notfall  = RECOVERY_FAILSAFE_MS nach dem Start piepsen, auch ohne erkannte Landung
// Von Hand: 'b' im seriellen Monitor, oder per Funk "BEEP=1" / "BEEP=0" von der Bodenstation.
#define RECOVERY_ENABLED      1
#define RECOVERY_LAUNCH_M     30.0f      // Hoehe ueber Einschaltort, ab der "gestartet" gilt
#define RECOVERY_STILL_M      2.0f       // erlaubte Hoehenschwankung am Boden
#define RECOVERY_STILL_MS     10000      // so lange ruhig = gelandet
#define RECOVERY_FAILSAFE_MS  (10UL * 60UL * 1000UL)  // spaetestens 10 min nach dem Start piepsen
#define RECOVERY_BEEP_ON_MS   500        // Piepsmuster: 0,5 s an ...
#define RECOVERY_BEEP_OFF_MS  1000       // ... 1 s aus (gut zu orten, spart Akku)

// --- Startton ------------------------------------------------------------------
// Nach dem Einschalten (Ende von setup): ESC-Startton wie bei einer Drohne = alles bereit.
// Fehlt der Drucksensor oder die SD-Karte, folgen danach 3 lange Toene als Warnung.
// Sauber nur mit passivem Buzzer; ein aktiver Buzzer (feste Tonhoehe) klingt dabei rau.
#define STARTUP_SOUND 1
