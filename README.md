# CanSat: Teensy 4.1 mit LoRa-Telemetrie

Ein CanSat in Getränkedosen-Größe, der während des Sinkflugs misst, speichert und live funkt:

- **Luftdruck, Temperatur und Höhe** (BMP280/BME280), 10× pro Sekunde
- **GPS-Position** und GPS-Höhe
- **Lauteste Tonfrequenz** über ein I2S-Mikrofon mit FFT, ~21× pro Sekunde. Ziel: den Ton eines Horns am
  Boden (1744 Hz) aus der Luft zu erkennen.
- **Speichern** aller Messungen auf der SD-Karte, **Funk** jede Sekunde per LoRa (868 MHz) an eine Bodenstation
- **Bergungspiepser** nach automatisch erkannter Landung

Die **Web-Bodenstation** am Laptop zeigt die Werte live auf Karte und Diagrammen, speichert sie und kann
Befehle an den CanSat zurückschicken (Luftdruck-Referenz, Piepser).

```
[BMP280]---I2C---\                                    ~~~ 868 MHz ~~~> [Waveshare USB-TO-LoRa-HF] --USB--> [Laptop: Web-Bodenstation]
[GPS]-----UART---[Teensy 4.1]--SPI--[RFM95W LoRa] ~~~/                                                      <~~ Befehle (QNH, Piepser)
[ICS-43434]-I2S--/   |    \--SD-Karte (flug_NNN.csv)
                     \--Buzzer (Startton, Bergungspiepser)
```

## Inhalt

1. [Aufbau des Repos](#aufbau-des-repos)
2. [Schnellstart](#schnellstart)
3. [Funktionen der Firmware](#funktionen-der-firmware)
4. [Web-Bodenstation](#web-bodenstation)
5. [Hardware: Schaltplan und Platinen](#hardware-schaltplan-und-platinen-kicad)
6. [Technische Details](#technische-details)

## Aufbau des Repos

| Ordner / Datei | Inhalt |
|---|---|
| [`include/config.h`](include/config.h) | Alle Pins, Funkparameter und Einstellungen an einer Stelle |
| [`src/main.cpp`](src/main.cpp) | Hauptprogramm: Ablauf, Funk (Senden und Befehle empfangen) |
| [`src/sensor.cpp`](src/sensor.cpp) | Luftdruck/Temperatur (BME280 oder BMP280, automatisch erkannt), Höhe, QNH im EEPROM |
| [`src/gps.cpp`](src/gps.cpp) | GPS-Auswertung (NMEA), Satelliten und Signalstärke für die Diagnose |
| [`src/mic.cpp`](src/mic.cpp) | Mikrofon und FFT, lauteste Frequenz |
| [`src/sdlog.cpp`](src/sdlog.cpp) | Speichern auf der SD-Karte |
| [`src/flight.cpp`](src/flight.cpp) | Flugphase: Start- und Landeerkennung am Luftdruck |
| [`src/buzzer.cpp`](src/buzzer.cpp) | Startton und Bergungspiepser |
| [`tools/web_station.py`](tools/web_station.py), [`tools/web/`](tools/web) | Web-Bodenstation (Python-Server + Browser-Oberfläche) |
| [`tools/lora_monitor.py`](tools/lora_monitor.py) | Roh-Monitor für den Waveshare-Stick (AT-Befehle, Fehlersuche) |
| [`hardware/`](hardware) | KiCad-Schaltplan und Platinen, Erzeugungsskripte, Bilder |
| `data/` | Aufzeichnungen der Bodenstation (nur lokal, nicht im Repo) |

## Schnellstart

**Firmware** (PlatformIO):

```bash
pio run -t upload        # bauen + flashen
pio device monitor       # serieller Monitor (115200)
```

**Bodenstation** (einmalig einrichten, dann starten):

```bash
python3 -m venv .venv
.venv/bin/pip install -r tools/requirements.txt
.venv/bin/python tools/web_station.py            # Live mit Stick → http://localhost:8080
```

Ohne Hardware ausprobieren: `.venv/bin/python tools/web_station.py --demo`

## Funktionen der Firmware

### Ablauf

`loop()` liest 10× pro Sekunde den Luftdruck und bestimmt daraus die Flugphase. Das Mikrofon liefert
~21× pro Sekunde ein FFT-Ergebnis, jedes wird mit allen aktuellen Werten auf die SD-Karte geschrieben.
Jede Sekunde geht eine Messwert-Zeile per Funk raus, dazwischen hört der Teensy auf Befehle der Bodenstation.
Gesendet wird im Hintergrund (`startTransmit` + DIO0-Interrupt), Mikrofon, SD und GPS laufen währenddessen weiter.

Alle 5 s erscheint im seriellen Monitor eine Statuszeile, z. B.
`[STATUS] am Boden | GPS: Fix, 7 Sats, 2026-11-26T14:03:05Z | Mic: RMS 812.3, 440.5 Hz | SD: flug_003.csv`.
Empfangene Funkpakete erscheinen als `[RX] … Bytes, RSSI …, SNR …: <Text>`.

Tasten im seriellen Monitor: `l` Ende der SD-Datei, `c` CrashReport, `b` Bergungspiepser an/aus,
`g` rohe GPS-Daten an/aus.

### SD-Karte

Eingebauter Slot des Teensy 4.1 (FAT32). Pro Start eine neue Datei `flug_000.csv`, `flug_001.csv`, …
mit **einer Zeile pro FFT-Ergebnis (~21/s)** und allen aktuellen Werten:

```
ms,utc,temp_c,druck_hpa,feuchte,hoehe_m,lat,lon,gps_hoehe_m,sats,gps_kmh,freq_hz,rms,peak
24046,2026-11-26T14:03:05Z,21.53,983.84,,12.4,53.143210,8.214560,15.2,7,0.4,440.5,812.3,51230
```

Leere Felder = kein Wert (kein GPS-Fix, kein Feuchtesensor, zu leise). Es wird jede Sekunde auf die Karte
geschrieben (`SD_FLUSH_MS`), bei Stromausfall geht also höchstens ~1 s verloren.
Anzeigen: `.venv/bin/python tools/web_station.py --replay /Volumes/<SD>/flug_000.csv`

### Funk-Datenformat

Eine CSV-Zeile pro Funkpaket (jede Sekunde, leere Felder = kein Wert):

```
Zaehler,ms,Temp_C,Druck_hPa,Feuchte_%,Hoehe_m,Lat,Lon,GPS_Hoehe_m,Sats,Freq_Hz
12,24000,21.53,983.84,,12.4,53.143210,8.214560,15.2,7,440.5
```

### Mikrofon

FFT: 44,1 kHz, 2048 Punkte (Hanning-Fenster) → 21,5 Hz Auflösung, ~21 Ergebnisse/s, Bereich 20–8000 Hz.
Unter `MIC_RMS_THRESHOLD` gilt es als still → keine Frequenz.

### Höhe und QNH

Höhe = `44330 · (1 − (p / QNH)^0,1903)` (barometrische Höhenformel). QNH ist der **relative Luftdruck (NHN)**
aus dem Wetterbericht, nicht der absolute. 1 hPa Fehler ≈ 8 m.

Der QNH kommt per Funk von der Bodenstation, wird im EEPROM des Teensy gespeichert und überlebt Neustarts
und Neu-Flashen. Ohne gespeicherten Wert gilt `SEA_LEVEL_HPA` aus `config.h` (1013,25).

Befehl `QNH=985.00` → Antwort `ACK,QNH,985.00` (400 ms verzögert, damit der Stick wieder empfangsbereit ist).
Der Teensy ist bei 1-s-Takt den Großteil der Zeit am Senden, QNH deshalb am besten **vor** dem Flug schicken.
Die Bodenstation wiederholt, bis das ACK kommt.

### Startton

Nach dem Einschalten spielt der Buzzer einen **ESC-Startton** wie bei einer Drohne: drei aufsteigende Töne
(G6–A6–H6), kurze Pause, dann zwei Töne (G6–D7): alles bereit. Fehlt der Drucksensor oder die SD-Karte, folgen
danach **3 lange Töne** als Warnung (Details im seriellen Monitor). Ausschalten: `STARTUP_SOUND 0` in `config.h`.
Sauber klingen die Töne nur mit einem passiven Buzzer, ein aktiver Buzzer (feste Tonhöhe) klingt dabei rau.

### Bergungspiepser

Die CanSat-Regeln der ESA empfehlen ein Bergungssystem (Piepser, Funkbake oder GPS), legen aber keinen
Ton, Takt oder Lautstärke fest. Der Buzzer piepst deshalb nach der Landung laut im Takt 0,5 s an / 1 s aus,
bis der CanSat ausgeschaltet wird. Einstellungen: `RECOVERY_*` in `config.h`.

- **Start:** mehr als 30 m über dem Einschaltort. Gemessen wird am Luftdruck gegenüber dem Druck beim
  Einschalten, ein neues QNH ändert daran nichts. **Deshalb erst am Startplatz einschalten.**
- **Landung:** mindestens 30 m unter der Gipfelhöhe und 10 s lang ruhig (±2 m). Schwebt eine Drohne vor dem
  Abwurf in der Höhe, löst das nicht aus.
- **Notfall:** spätestens 10 min nach dem Start piepst er auch ohne erkannte Landung.
- **Von Hand:** `b` im seriellen Monitor (zum Testen).
- **Per Funk:** Knopf **🔊 Piepser an / 🔇 Piepser aus** in der Web-Bodenstation. Die Station sendet `BEEP=1`
  bzw. `BEEP=0` jeweils direkt nach einem empfangenen Datenpaket (nur dann hört der Teensy zu), bis er mit
  `ACK,BEEP,1` bzw. `ACK,BEEP,0` antwortet (höchstens 10 Versuche). Der Knopf wird rot, solange der Teensy
  bestätigt hat, dass er piepst.
- Die Statuszeile zeigt die Flugphase (`am Boden`, `im Flug`, `gelandet`).

## Web-Bodenstation

```bash
.venv/bin/python tools/web_station.py            # Live mit Stick → http://localhost:8080
.venv/bin/python tools/web_station.py --lan      # zusätzlich für Handys/Tablets im selben WLAN
.venv/bin/python tools/web_station.py --demo     # simulierter Flug, ohne Hardware
.venv/bin/python tools/web_station.py --replay data/flug_….csv --speed 5   # Aufnahme oder SD-Datei abspielen
```

Multiview im Browser (alles auf einem Bildschirm, jedes Panel per ⤢ vergrößerbar, Esc schließt):

- **Karte** (OpenStreetMap/Satellit) mit Flugspur, Start- und aktueller Position, „folgen“, Link zu Google Maps.
  **📍 Mein Standort** zeigt Entfernung und Richtung vom eigenen Handy/Laptop zur CanSat, für die Bergung.
- **Diagramme:** Höhe (Barometer + GPS), Steig-/Sinkrate, Temperatur, Luftdruck, Mikrofon-Frequenz;
  Zeitfenster 1/5/15 min/alles, Mauszeiger zeigt Werte.
- **Kennzahlen:** Höhe, Steigrate + Flugphase, Max. Höhe, Temperatur, Druck, GPS-Fix/Satelliten,
  Distanz vom Start, Frequenz, Empfangsquote.
- **Verbindung:** Status (OK / verzögert / verloren), Alter des letzten Pakets, Paketabstand, verlorene Pakete,
  Pakete/min, verworfene Zeilen, Teensy-Neustarts.
- **QNH senden** direkt aus der Kopfzeile (mit Bestätigung vom Teensy). Danach bzw. per **„Start = jetzt“**
  wird der Bezugspunkt für „über Start“ und Max. Höhe neu gesetzt.
- **Piepser-Knopf** für den Bergungspiepser (siehe oben).
- **Funk-Log** mit allen Rohzeilen, Bestätigungen und Fehlern; **CSV-Download** der laufenden Aufnahme.
- Speichert jede Messung als `data/flug_<datum>_<uhrzeit>.csv` (Spalten: `empfangen,zaehler,ms,temp_c,druck_hpa,feuchte,hoehe_m,lat,lon,gps_hoehe_m,sats,freq_hz`);
  verbindet sich nach Abziehen des Sticks automatisch neu.
- `--replay` liest sowohl Bodenstations-Dateien als auch die SD-Karten-Dateien des Teensy.
- Beschädigte Funkzeilen werden per Plausibilitätscheck verworfen.
- Beim Verbinden stellt die Station den Spreading Factor des Sticks selbst auf `LORA_SF` aus `config.h` (oder `--sf N`).

Nur Python-Standardbibliothek + pyserial. Karte und Leaflet kommen aus dem Internet; ohne Netz zeigt
das Kartenpanel die Flugspur als einfache Skizze (Meter relativ zum Start), alle Diagramme laufen offline.
Immer nur **ein** Programm gleichzeitig am Stick-Port (sonst teilen sich die Programme die Daten).

## Hardware: Schaltplan und Platinen (KiCad)

`hardware/cansat.kicad_pro` in KiCad öffnen (ab Version 9). Schaltplan als PDF: [`hardware/cansat.pdf`](hardware/cansat.pdf),
Bilder: [`hardware/img/`](hardware/img).

**Aufbau in der Dose (Ø 66 × 115 mm):**

| Platine | Maße | Inhalt |
|---|---|---|
| Basis | rund, Ø 60 mm | 2S-LiPo (JST-PH), Schalter, AMS1117-5.0 und AMS1117-3.3, RFM95W mit Antennenanschluss J2, Buzzer, Buchse J6. Unterseite komplett GND |
| Hauptplatine | 45 × 80 mm, steht senkrecht auf der Basis | Teensy 4.1, BMP280 (J3), Mikrofon ICS-43434 (J4, weit weg vom SPI), GPS-Stecker für SparkFun SAM-M10Q (J5, oben zum Deckel), Qwiic-Buchse J8 für den Lage-Sensor BNO085, gewinkelte Stiftleiste J7 |

- **Versorgung:** 2S-LiPo (6,0–8,4 V) → Schalter → AMS1117-5.0 (+5V: Teensy VIN, Buzzer) → AMS1117-3.3
  (+3V3_RF: Funk, GPS). Sensoren am 3,3-V-Pin des Teensy. Der 5-V-Regler wird warm (bis ~0,8 W).
- **Steckverbinder J6/J7** (1 × 12, Raster 2,54 mm): 1–2 +5V, 3–4 GND, 5 +3V3_RF, 6 DIO0, 7 SCK, 8 MOSI,
  9 MISO, 10 NSS, 11 RST, 12 BUZZER. Versorgung und Masse doppelt, damit ein Wackelkontakt bei Stößen nicht
  zum Neustart führt. Die Bestückungsseite der Hauptplatine zeigt zur Funkseite der Basis.
- **J8** (Qwiic/STEMMA QT, JST-SH 4-polig): 1 GND, 2 +3V3, 3 SDA (Pin 18), 4 SCL (Pin 19). Der BNO085 (Adresse
  0x4A) wird per Qwiic-Kabel angesteckt und teilt sich den I2C-Bus mit dem BMP280 (0x76).
- **Buzzer:** aktiv, über Transistor Q1 mit Freilaufdiode D1.
- **Stand:** Schaltplan und Platine sind schon für SAM-M10Q und BNO085 gezeichnet, die Firmware nutzt noch
  NEO-6M (9600 Baud) und hat keinen BNO085-Treiber.

Alles wird von Skripten erzeugt:

```bash
cd hardware
python3 gen_schematic.py      # Schaltplan, Symbol- und Footprint-Tabellen
python3 gen_teensy_fp.py      # Footprint Cansat:Teensy41
/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3 gen_pcb.py
```

`gen_pcb.py` lädt die offiziellen KiCad-Footprints, platziert sie, verlegt die Leiterbahnen mit einem
eigenen Router (0,2-mm-Raster, 2 Lagen), füllt die GND-Flächen und führt den DRC aus (Bericht `drc.rpt`).
DRC: keine Fehler. Gemeldet werden nur die 10 Verbindungen über J6/J7 (zwei Platinen in einer Datei, gewollt)
und Warnungen zu Symbolfeldern (in KiCad mit *Platine aus Schaltplan aktualisieren*, F8, behoben).

> **Achtung:** `gen_schematic.py` und `gen_pcb.py` überschreiben `cansat.kicad_sch` bzw. `cansat.kicad_pcb`.
> Änderungen, die direkt in KiCad gemacht wurden, gehen dabei verloren: erst ins Skript übernehmen.

**Vor der Bestellung prüfen:**
- Teensy-Footprint mit der PJRC-Pinout-Karte vergleichen.
- Steckrichtung J6/J7 und Höhe in der Dose mit einem Probeaufbau prüfen. Die Hauptplatine zusätzlich
  halten, z. B. mit einem 3D-gedruckten Halter.
- Sitz von Schalter und Antennendraht (λ/4 = 82 mm) passend zu den Öffnungen in der Dose wählen.
- Platz für den Akku unter oder neben der Basis einplanen.

## Technische Details

### Pin-Übersicht

| Pins | Belegt durch |
|---|---|
| 0, 1 | GPS (Serial1) |
| 2, 9, 10, 11, 12, 13 | RFM95W |
| 4 | Buzzer (Startton, Bergungspiepser) |
| 8, 20, 21 (23 MCLK von der Audio-Library) | Mikrofon (I2S) |
| 18, 19 | BMP280 (I2C), später auch BNO085 |

### Verkabelung auf dem Steckbrett

| RFM95W | Teensy 4.1 | Hinweis |
|---|---|---|
| 3.3V | 3.3V | **nicht** an 5V/VIN |
| GND | GND | |
| SCK | 13 | |
| MISO | 12 | |
| MOSI | 11 | |
| NSS / CS | 10 | |
| RESET | 9 | |
| DIO0 / G0 | 2 | Interrupt |
| ANT | Antenne | λ/4-Draht ≈ 8,2 cm für 868 MHz, **nie ohne Antenne senden** |

Der nackte RFM95W hat 2,0 mm Pad-Raster → Adapterplatine oder Drähte direkt anlöten.

| GY-BME280 / GY-BMP280 | Teensy 4.1 |
|---|---|
| VCC / VIN | 3.3V |
| GND | GND |
| SCL | 19 |
| SDA | 18 |

Adresse 0x76 oder 0x77 wird automatisch erkannt, ebenso BME280 (mit Feuchte) vs. BMP280 (ohne).

| GPS GY-GPS6MV2 (NEO-6M, 9600 Baud) | Teensy 4.1 | Hinweis |
|---|---|---|
| VCC | 3.3V (oder VIN/5V) | Board hat eigenen Regler; TX-Pegel ist immer 3,3 V |
| GND | GND | |
| TX | 0 (RX1) | über Kreuz |
| RX | 1 (TX1) | |

Antenne zum Himmel, am besten draußen. Erster Fix kann einige Minuten dauern; die LED blinkt bei Fix.

| ICS-43434 | Teensy 4.1 |
|---|---|
| 3V3 | 3.3V (max. 3,6 V!) |
| GND | GND |
| BCLK | 21 |
| WS / LRCL | 20 |
| DOUT | 8 |
| SEL | GND (linker Kanal) |

### Störung Mikrofon ↔ Funk

Die I2S-Takte (BCLK 2,8 MHz auf Pin 21, MCLK 11,3 MHz auf Pin 23) streuten auf dem Steckbrett auf die
SPI-Leitungen des RFM95 ein → sporadisch Fehler `-16` (SPI-Schreibfehler), etwa jedes zweite Paket.
Gegenmaßnahmen in der Firmware:

- MCLK (Pin 23) wird abgeschaltet, das ICS-43434 braucht ihn nicht.
- Während jeder SPI-Kommunikation mit dem RFM95 werden BCLK/LRCLK kurz abgeschaltet (`micPause()`/`micResume()`);
  das Audio direkt danach wird verworfen.
- `radio.begin()` wird bis zu 5×, ein Paket mit SPI-Fehler 1× wiederholt.

Ergebnis: 0 Fehler. Auf der Platine liegt das Mikrofon deshalb weit weg von den SPI-Leitungen.

### Reichweite und Sendetakt

Eingestellt: **1 Paket pro Sekunde mit SF10**, BW 125 kHz, CR 4/5, 14 dBm (25 mW). SF10 ist der größte
Spreading Factor, der in 1 s passt.

| SF | Sendezeit (24–62 Byte) | Gewinn ggü. SF7 | passt in 1 s? |
|---|---|---|---|
| 9 | 0,23–0,39 s | +5 dB | ja |
| **10** | **0,41–0,74 s** | **+7,5 dB** | **ja** |
| 11 | 0,9–1,6 s | +10 dB | nein |
| 12 | 1,6–3,0 s | +12,5 dB | nein |

Gemessen: SF12 alle 5 s → ~700 m (Bodentest). SF10 hat 5 dB weniger. Für 1000 m bei 1 s muss die Hardware
den Unterschied bringen (~10 dB):
- **Bodenstation:** 868-MHz-Richtantenne (Yagi, 7–10 dBi) oder Rundstrahler mit 5–8 dBi statt der Stummelantenne
  am Stick, über SMA-Kabel und **hoch** montiert (Stativ, 2–3 m). Empfangsgewinn zählt nicht zur Sendeleistungsgrenze.
- **CanSat:** richtige 868-MHz-Antenne oder λ/4-Draht (8,2 cm) mit 2–4 Gegengewicht-Drähten an GND, senkrecht.
- Im Flug (CanSat in der Luft, freie Sicht) ist die Reichweite deutlich größer als im Bodentest.

> **Duty-Cycle:** Im 868,0–868,6-MHz-Band sind 1 % Sendezeit und 25 mW ERP (~14 dBm) erlaubt.
> SF10 jede Sekunde sind **~40–74 %** → nur für kurze Tests und Flüge (ggf. mit Genehmigung/Wettbewerbsregeln).

Ein Befehl der Bodenstation belegt den Kanal (SF10 ~0,35 s); währenddessen kann der Stick ein Teensy-Paket
verpassen. Deshalb sendet die Station Befehle nur direkt nach einem empfangenen Paket und wiederholt sparsam.

### Waveshare-Stick: Parameter abgleichen

Beide Seiten müssen identisch sein:

| Parameter | Teensy (`config.h`) | Waveshare-Stick |
|---|---|---|
| Frequenz | 868.0 MHz | Kanal 18 (`AT+TXCH`/`AT+RXCH`, Frequenz = 850 + Kanal MHz) |
| Bandbreite | 125 kHz | `AT+BW=0` (125 kHz) |
| Spreading Factor | 10 | `AT+SF=10` (stellt die Bodenstation selbst ein) |
| Coding Rate | 4/5 | `AT+CR=1` (4/5) |
| Sync Word | 0x12 | funktioniert ✅ |
| Header | `00 00 00 11` | wird vom Stick hinzugefügt/entfernt |

**Getestet (FW 1.2):** Der Stick setzt im Stream-Modus (`AT+MODE=1`, NETID 0, ADDR 0) die 4 Bytes `00 00 00 11`
vor die Nutzdaten und erwartet sie auch beim Empfang. Ohne diesen Header verwirft er Pakete vom Teensy.
Bei anderer NETID/ADDR ändert sich der Header vermutlich → wie unter Fehlersuche neu mitschneiden.

**AT-Modus von Hand:** Bodenstation beenden, dann mit dem Roh-Monitor:

```bash
ls /dev/tty.usb*                          # Port finden (sonst Treiber laut Waveshare-Wiki installieren)
.venv/bin/python tools/lora_monitor.py    # Empfangen + AT-Befehle senden
```

`+++` (schaltet in den AT-Modus **und wieder zurück**) → `AT+SF=10` → `AT+PWR=14` → `AT+ALLP?`
(erste Zahl = SF, vierte = Leistung) → `AT+EXIT`. Den KEY-Taster beim Einstecken nicht gedrückt halten
(Firmware-Flash-Modus). Befehlsliste: [Waveshare Wiki – USB-TO-LoRa-xF](https://www.waveshare.com/wiki/USB-TO-LoRa-xF).

### Fehlersuche

Waveshare gibt an, dass der Stick nur mit eigenen Modulen kompatibel ist, seine Firmware hängt eigene Header-Bytes an.

1. Am Stick (`lora_monitor.py`) z. B. `ABC` senden.
2. Teensy-Ausgabe ansehen: `[RX] 7 Bytes …: ....ABC` heißt, vor `ABC` stehen 4 Header-Bytes (als `.` angezeigt).
3. Diese Bytes in `config.h` bei `TX_HEADER_BYTES` eintragen, z. B. `{0x00, 0x01}`.
4. Kommt gar nichts an: Frequenz, SF, BW und Sync Word prüfen.

Startet der Teensy unerwartet neu, zeigt `c` im seriellen Monitor den CrashReport des letzten Laufs.
Hat das GPS keinen Fix, zeigt die Statuszeile Satelliten in Sicht und das beste Signal (für einen Fix ~30 dB-Hz nötig);
`g` zeigt die rohen NMEA-Sätze.
