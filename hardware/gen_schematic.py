#!/usr/bin/env python3
"""Erzeugt den KiCad-Schaltplan hardware/cansat.kicad_sch (Entwurf).

Benutzung:
    python3 hardware/gen_schematic.py
    (KiCad muss installiert sein: die Bauteilsymbole werden aus den KiCad-Bibliotheken kopiert)

Die Verbindungen werden ueber Netz-Labels an jedem Pin hergestellt (gleicher Name = verbunden),
nicht ueber gezeichnete Draehte. Das ist in KiCad gueltig und laesst sich leicht aendern:
Netze in NETS unten anpassen und das Skript erneut ausfuehren.

Pinbelegung = Firmware (include/config.h, README).
"""
import os
import re
import uuid

KICAD_SYM = os.environ.get(
    "KICAD_SYMBOL_DIR", "/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cansat.kicad_sch")
PROJECT = "cansat"
ROOT_UUID = "6f1c2c1e-5b1e-4c55-9a43-0c0a5a7c1a01"


def uid():
    return str(uuid.uuid4())


def symbol_uuid(ref):
    """Feste UUID je Referenz, damit die Platine (gen_pcb.py) die Symbole wiederfindet."""
    return str(uuid.uuid5(uuid.UUID(ROOT_UUID), ref))


# ---------------------------------------------------------------------------
# Bibliothekssymbole lesen
# ---------------------------------------------------------------------------
def balanced(text, start):
    d = 0
    for j in range(start, len(text)):
        if text[j] == "(":
            d += 1
        elif text[j] == ")":
            d -= 1
            if d == 0:
                return text[start:j + 1]
    raise ValueError("unbalanced")


def top_blocks(sym, head):
    """Alle direkten Unterbloecke von sym, die mit head beginnen (z. B. '(property ')."""
    out, d, i = [], 0, 0
    while i < len(sym):
        c = sym[i]
        if c == "(":
            if d == 1 and sym.startswith(head, i):
                b = balanced(sym, i)
                out.append(b)
                i += len(b)
                continue
            d += 1
        elif c == ")":
            d -= 1
        elif c == '"':
            i = sym.index('"', i + 1)
        i += 1
    return out


_cache = {}


def raw_symbol(lib, name):
    key = (lib, name)
    if key not in _cache:
        text = open(os.path.join(KICAD_SYM, lib + ".kicad_sym")).read()
        i = text.index('\t(symbol "%s"' % name)
        _cache[key] = balanced(text, i + 1)
    return _cache[key]


def flat_symbol(lib, name):
    """Symbol ohne 'extends' (Schaltplaene brauchen die vollstaendige Definition)."""
    sym = raw_symbol(lib, name)
    m = re.search(r'\(extends "([^"]+)"\)', sym)
    if not m:
        return sym
    parent = flat_symbol(lib, m.group(1))
    pname = m.group(1)
    child_props = {re.match(r'\(property "([^"]+)"', p).group(1): p for p in top_blocks(sym, "(property ")}
    out = parent.replace('(symbol "%s"' % pname, '(symbol "%s"' % name, 1)
    out = out.replace('(symbol "%s_' % pname, '(symbol "%s_' % name)
    for p in top_blocks(parent, "(property "):
        k = re.match(r'\(property "([^"]+)"', p).group(1)
        if k in child_props:
            out = out.replace(p, child_props.pop(k), 1)
    if child_props:  # zusaetzliche Eigenschaften des Kindes anhaengen
        i = out.index("(symbol ", 1)
        out = out[:i] + "\n".join(child_props.values()) + "\n" + out[i:]
    return out


PIN_RE = re.compile(r'\(pin (\w+) \w+\s*\(at ([-\d.]+) ([-\d.]+) (\d+)\)\s*\(length [\d.]+\)'
                    r'[\s\S]*?\(name "([^"]*)"[\s\S]*?\(number "([^"]*)"')


def pins_of(sym):
    return {m.group(6): (float(m.group(2)), float(m.group(3)), int(m.group(4)), m.group(5))
            for m in PIN_RE.finditer(sym)}


# ---------------------------------------------------------------------------
# Eigenes Symbol: Teensy 4.1 (nur die benutzten Pins, benannt wie auf dem Board)
# ---------------------------------------------------------------------------
TEENSY_LEFT = [("VIN", "power_in"), ("3V3", "power_out"), ("GND", "power_in")]
TEENSY_RIGHT = ["0", "1", "2", "4", "8", "9", "10", "11", "12", "13", "18", "19", "20", "21"]


def teensy_symbol():
    h = (len(TEENSY_RIGHT) + 1) * 2.54
    top = round(h / 2 / 2.54) * 2.54
    pins = []
    for i, (n, t) in enumerate(TEENSY_LEFT):
        y = top - 2.54 * (i + 1)
        pins.append((t, -12.7, y, 0, n, n))
    for i, n in enumerate(TEENSY_RIGHT):
        y = top - 2.54 * (i + 1)
        pins.append(("bidirectional", 12.7, y, 180, "D" + n, n))
    font = '(effects (font (size 1.27 1.27)))'
    pin_txt = "\n".join(
        f'(pin {t} line (at {x:g} {y:g} {a}) (length 2.54) (name "{nm}" {font}) (number "{num}" {font}))'
        for t, x, y, a, nm, num in pins)
    bottom = top - h
    return f'''(symbol "Teensy41"
  (pin_numbers (hide yes)) (pin_names (offset 1.016)) (exclude_from_sim no) (in_bom yes) (on_board yes)
  (property "Reference" "U" (at -10.16 {top + 2.54:g} 0) (effects (font (size 1.27 1.27)) (justify left)))
  (property "Value" "Teensy 4.1" (at 10.16 {top + 2.54:g} 0) (effects (font (size 1.27 1.27)) (justify right)))
  (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
  (property "Datasheet" "https://www.pjrc.com/store/teensy41.html" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
  (property "Description" "Teensy 4.1 (nur benutzte Pins). Footprint Cansat:Teensy41 (hardware/Cansat.pretty)." (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
  (symbol "Teensy41_0_1" (rectangle (start -10.16 {top:g}) (end 10.16 {bottom:g}) (stroke (width 0.254) (type default)) (fill (type background))))
  (symbol "Teensy41_1_1"
{pin_txt}
  )
)'''


CUSTOM = {("Cansat", "Teensy41"): teensy_symbol()}


def lib_symbol(lib, name):
    if (lib, name) in CUSTOM:
        return CUSTOM[(lib, name)]
    return flat_symbol(lib, name)


# ---------------------------------------------------------------------------
# Bauteile: (Referenz, Bibliothek, Symbol, Wert, x, y, {Pinnummer: Netz oder None = nicht verbunden})
# Koordinaten in mm auf einem A3-Blatt (Raster 2,54 mm). Footprints stehen in FOOTPRINTS,
# die Zuordnung zu den Platinen in BOARD (wird von gen_pcb.py benutzt).
# ---------------------------------------------------------------------------
NC = None
SPI_IF = {  # Platinenstecker Basis <-> Hauptplatine (1x12), auf beiden Seiten gleich belegt
    "1": "+5V", "2": "+5V", "3": "GND", "4": "GND", "5": "+3V3_RF", "6": "LORA_DIO0",
    "7": "SPI_SCK", "8": "SPI_MOSI", "9": "SPI_MISO", "10": "LORA_NSS", "11": "LORA_RST", "12": "BUZZER"}
PARTS = [
    # --- Stromversorgung (Basisplatine) -------------------------------------
    ("J1", "Connector_Generic", "Conn_01x02", "2S-LiPo 7,4 V (JST-PH)", 38.1, 50.8, {"1": "VBAT", "2": "GND"}),
    ("SW1", "Switch", "SW_SPDT", "Ein/Aus", 66.04, 50.8, {"2": "VBAT", "1": "VBAT_SW", "3": NC}),
    ("U4", "Regulator_Linear", "AMS1117-5.0", "AMS1117-5.0", 99.06, 50.8, {"3": "VBAT_SW", "1": "GND", "2": "+5V"}),
    ("C7", "Device", "C", "10u 16V", 86.36, 76.2, {"1": "VBAT_SW", "2": "GND"}),
    ("C8", "Device", "C", "22u", 111.76, 76.2, {"1": "+5V", "2": "GND"}),
    ("U2", "Regulator_Linear", "AMS1117-3.3", "AMS1117-3.3", 139.7, 50.8, {"3": "+5V", "1": "GND", "2": "+3V3_RF"}),
    ("C4", "Device", "C", "22u", 152.4, 76.2, {"1": "+3V3_RF", "2": "GND"}),
    ("#FLG01", "power", "PWR_FLAG", "PWR_FLAG", 38.1, 76.2, {"1": "VBAT_SW"}),
    ("#FLG02", "power", "PWR_FLAG", "PWR_FLAG", 53.34, 76.2, {"1": "GND"}),
    # --- Platinenstecker ------------------------------------------------------
    ("J6", "Connector_Generic", "Conn_01x12", "Buchse Basis (zur Hauptplatine)", 175.26, 104.14, SPI_IF),
    ("J7", "Connector_Generic", "Conn_01x12", "Stecker Hauptplatine (gewinkelt)", 223.52, 104.14, SPI_IF),
    # --- Teensy (Hauptplatine) ----------------------------------------------
    ("U1", "Cansat", "Teensy41", "Teensy 4.1", 210.82, 55.88, {
        "VIN": "+5V", "3V3": "+3V3", "GND": "GND",
        "0": "GPS_TX", "1": "GPS_RX", "2": "LORA_DIO0", "4": "BUZZER",
        "8": "I2S_DOUT", "9": "LORA_RST", "10": "LORA_NSS", "11": "SPI_MOSI",
        "12": "SPI_MISO", "13": "SPI_SCK", "18": "I2C_SDA", "19": "I2C_SCL",
        "20": "I2S_WS", "21": "I2S_BCLK"}),
    # --- Funk (Basisplatine) ------------------------------------------------
    ("U3", "RF_Module", "RFM95W-868S2", "RFM95W-868S2", 299.72, 63.5, {
        "1": "GND", "8": "GND", "10": "GND", "13": "+3V3_RF",
        "2": "SPI_MISO", "3": "SPI_MOSI", "4": "SPI_SCK", "5": "LORA_NSS", "6": "LORA_RST",
        "14": "LORA_DIO0", "15": NC, "16": NC, "11": NC, "12": NC, "7": NC, "9": "ANT"}),
    ("C1", "Device", "C", "100n", 327.66, 101.6, {"1": "+3V3_RF", "2": "GND"}),
    ("C2", "Device", "C", "10u", 342.9, 101.6, {"1": "+3V3_RF", "2": "GND"}),
    ("J2", "Connector_Generic", "Conn_01x02", "Antenne: 1 = Draht 82 mm, 2 = GND/Dipolarm", 360.68, 55.88,
     {"1": "ANT", "2": "GND"}),
    # --- Sensoren (Hauptplatine, Breakout-Module auf Buchsenleisten) --------
    ("J3", "Connector_Generic", "Conn_01x06", "GY-BMP280: VCC GND SCL SDA CSB SDO", 40.64, 162.56, {
        "1": "+3V3", "2": "GND", "3": "I2C_SCL", "4": "I2C_SDA", "5": "+3V3", "6": "GND"}),
    ("J4", "Connector_Generic", "Conn_01x06", "ICS-43434: 3V GND BCLK WS DOUT SEL", 106.68, 162.56, {
        "1": "+3V3", "2": "GND", "3": "I2S_BCLK", "4": "I2S_WS", "5": "I2S_DOUT", "6": "GND"}),
    ("J5", "Connector_Generic", "Conn_01x04", "GPS SparkFun SAM-M10Q: 3V3 RX TX GND (Kabel zum Deckel)", 172.72, 160.02, {
        "1": "+3V3_RF", "2": "GPS_RX", "3": "GPS_TX", "4": "GND"}),
    ("C5", "Device", "C", "100n", 200.66, 185.42, {"1": "+3V3_RF", "2": "GND"}),
    ("C6", "Device", "C", "10u", 215.9, 185.42, {"1": "+3V3_RF", "2": "GND"}),
    ("J8", "Connector_Generic_MountingPin", "Conn_01x04_MountingPin", "Qwiic: IMU Adafruit BNO085 (GND 3V3 SDA SCL)",
     246.38, 160.02, {"1": "GND", "2": "+3V3", "3": "I2C_SDA", "4": "I2C_SCL", "MP": "GND"}),
    # --- Buzzer (Basisplatine) ----------------------------------------------
    ("BZ1", "Device", "Buzzer", "Aktiver Buzzer 5 V (12 mm)", 335.28, 152.4, {"1": "+5V", "2": "BZ_K"}),
    ("D1", "Diode", "1N4148W", "1N4148W", 312.42, 152.4, {"1": "+5V", "2": "BZ_K"}),
    ("Q1", "Transistor_BJT", "BC817", "BC817", 335.28, 180.34, {"1": "BZ_B", "3": "BZ_K", "2": "GND"}),
    ("R1", "Device", "R", "1k", 302.26, 180.34, {"1": "BUZZER", "2": "BZ_B"}),
]

FOOTPRINTS = {
    "J1": "Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical",
    "SW1": "Button_Switch_SMD:SW_SPDT_PCM12",
    "U4": "Package_TO_SOT_SMD:SOT-223-3_TabPin2",
    "U2": "Package_TO_SOT_SMD:SOT-223-3_TabPin2",
    "C7": "Capacitor_SMD:C_1206_3216Metric", "C8": "Capacitor_SMD:C_1206_3216Metric",
    "C4": "Capacitor_SMD:C_1206_3216Metric",
    "C1": "Capacitor_SMD:C_0805_2012Metric", "C2": "Capacitor_SMD:C_0805_2012Metric",
    "C5": "Capacitor_SMD:C_0805_2012Metric", "C6": "Capacitor_SMD:C_0805_2012Metric",
    "J6": "Connector_PinSocket_2.54mm:PinSocket_1x12_P2.54mm_Vertical",
    "J7": "Connector_PinHeader_2.54mm:PinHeader_1x12_P2.54mm_Horizontal",
    "U1": "Cansat:Teensy41",
    "U3": "RF_Module:HOPERF_RFM9XW_SMD",
    "J2": "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
    "J3": "Connector_PinSocket_2.54mm:PinSocket_1x06_P2.54mm_Vertical",
    "J4": "Connector_PinSocket_2.54mm:PinSocket_1x06_P2.54mm_Vertical",
    "J5": "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical",
    "J8": "Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal",
    "BZ1": "Buzzer_Beeper:Buzzer_12x9.5RM7.6",
    "D1": "Diode_SMD:D_SOD-123",
    "Q1": "Package_TO_SOT_SMD:SOT-23",
    "R1": "Resistor_SMD:R_0805_2012Metric",
}

BOARD = {  # welche Bauteile auf welche Platine
    "base": ["J1", "SW1", "U4", "C7", "C8", "U2", "C4", "J6", "U3", "C1", "C2", "J2", "BZ1", "D1", "Q1", "R1"],
    "main": ["U1", "J7", "J3", "J4", "J5", "C5", "C6", "J8"],
}

NOTES = [
    (27.94, 30.48, "Stromversorgung 2S-LiPo (Basisplatine)"),
    (170.18, 30.48, "Teensy 4.1 (Hauptplatine)"),
    (269.24, 30.48, "LoRa RFM95W 868 MHz (Basisplatine, am Rand)"),
    (162.56, 83.82, "Platinenstecker Basis <-> Hauptplatine"),
    (27.94, 137.16, "Sensoren, GPS SAM-M10Q und IMU BNO085 (Hauptplatine)"),
    (289.56, 137.16, "Buzzer (Basisplatine, Pin 4 ueber Transistor)"),
    (27.94, 236.22, "Hinweise:\n"
     "- Verbindungen ueber Netz-Labels: gleicher Name = verbunden.\n"
     "- 2S-LiPo (6,0-8,4 V) -> AMS1117-5.0 (+5V: Teensy VIN, Buzzer) -> AMS1117-3.3 (+3V3_RF: Funk, GPS).\n"
     "  Verlustleistung U4 bis ~0,8 W: Kupferflaeche am Tab gross lassen.\n"
     "- +3V3 = 3,3-V-Pin des Teensy (nur Sensoren).\n"
     "- C1/C2 direkt an RFM95W-Pin 3.3V, C5/C6 direkt am GPS-Stecker.\n"
     "- GPS SAM-M10Q nur 3,3 V; UART wie bisher (Pin 0/1), ab Werk 38400 Baud (in Firmware pruefen).\n"
     "- J8 Qwiic/STEMMA QT (JST-SH 4-pol.): BNO085 per Qwiic-Kabel, I2C-Adresse 0x4A; BMP280 0x76 am selben Bus.\n"
     "- ANT-Leitung U3 -> J2 kurz; Unterseite der Basisplatine komplett GND.\n"
     "- I2S (Pins 8, 20, 21) nicht parallel zu SPI (10-13); Pin 23 (MCLK) nicht verbinden.\n"
     "- Teensy-Footprint Cansat:Teensy41 (Pinbelegung laut PJRC-Pinout-Karte, vor Bestellung pruefen)."),
]


# ---------------------------------------------------------------------------
# Schaltplan schreiben
# ---------------------------------------------------------------------------
def fmt(v):
    return f"{round(v, 4):g}"


def main():
    used = {}
    for ref, lib, name, val, x, y, nets in PARTS:
        used.setdefault((lib, name), lib_symbol(lib, name))

    libsyms = []
    for (lib, name), sym in used.items():
        libsyms.append(sym.replace('(symbol "%s"' % name, '(symbol "%s:%s"' % (lib, name), 1))

    items = []
    font = "(effects (font (size 1.27 1.27))"
    for ref, lib, name, val, x, y, nets in PARTS:
        sym = used[(lib, name)]
        pins = pins_of(sym)
        missing = set(nets) - set(pins)
        if missing:
            raise SystemExit(f"{ref}: unbekannte Pins {missing}, vorhanden: {sorted(pins)}")
        props = []
        for p in top_blocks(sym, "(property "):
            k = re.match(r'\(property "([^"]+)"', p).group(1)
            m = re.search(r'\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)', p)
            px, py, pa = float(m.group(1)), float(m.group(2)), m.group(3)
            p = p.replace(m.group(0), f"(at {fmt(x + px)} {fmt(y - py)} {pa})", 1)
            if k == "Reference":
                p = re.sub(r'\(property "Reference" "[^"]*"', f'(property "Reference" "{ref}"', p, count=1)
            if k == "Footprint" and ref in FOOTPRINTS:
                p = re.sub(r'\(property "Footprint" "[^"]*"', f'(property "Footprint" "{FOOTPRINTS[ref]}"', p, count=1)
            if k == "Value":
                p = re.sub(r'\(property "Value" "[^"]*"', f'(property "Value" "{val}"', p, count=1)
            props.append(p)
        pin_uuids = "\n".join(f'(pin "{n}" (uuid "{uid()}"))' for n in pins)
        items.append(f'''(symbol (lib_id "{lib}:{name}") (at {fmt(x)} {fmt(y)} 0) (unit 1)
  (exclude_from_sim no) (in_bom {"no" if ref.startswith("#") else "yes"}) (on_board {"no" if ref.startswith("#") else "yes"}) (dnp no)
  (uuid "{symbol_uuid(ref)}")
  {chr(10).join(props)}
  {pin_uuids}
  (instances (project "{PROJECT}" (path "/{ROOT_UUID}" (reference "{ref}") (unit 1))))
)''')
        for num, (px, py, pa, pname) in pins.items():
            sx, sy = x + px, y - py
            if num not in nets or nets[num] is None:
                items.append(f'(no_connect (at {fmt(sx)} {fmt(sy)}) (uuid "{uid()}"))')
                continue
            # Label zeigt vom Pin weg: Pin links (0) -> Text nach links, rechts (180) -> nach rechts,
            # unten (90) -> nach unten, oben (270) -> nach oben
            la, just = {0: (180, "right bottom"), 180: (0, "left bottom"),
                        90: (270, "right bottom"), 270: (90, "left bottom")}[pa]
            items.append(f'(label "{nets[num]}" (at {fmt(sx)} {fmt(sy)} {la}) (fields_autoplaced yes) '
                         f'{font} (justify {just})) (uuid "{uid()}"))')

    for x, y, txt in NOTES:
        size = "2" if "\n" not in txt else "1.6"
        txt = txt.replace('"', "'").replace("\n", "\\n")
        items.append(f'(text "{txt}" (exclude_from_sim no) (at {fmt(x)} {fmt(y)} 0) '
                     f'(effects (font (size {size} {size})) (justify left bottom)) (uuid "{uid()}"))')

    sch = f'''(kicad_sch
  (version 20250114)
  (generator "gen_schematic.py")
  (generator_version "9.0")
  (uuid "{ROOT_UUID}")
  (paper "A3")
  (title_block (title "CanSat LoRa - Schaltplan-Entwurf") (comment 1 "Erzeugt mit hardware/gen_schematic.py"))
  (lib_symbols
{chr(10).join(libsyms)}
  )
{chr(10).join(items)}
  (sheet_instances (path "/" (page "1")))
  (embedded_fonts no)
)
'''
    with open(OUT, "w") as f:
        f.write(sch)
    # eigene Symbolbibliothek (Teensy 4.1) + Projekt-Bibliothekstabelle
    here = os.path.dirname(OUT)
    with open(os.path.join(here, "Cansat.kicad_sym"), "w") as f:
        f.write('(kicad_symbol_lib (version 20241209) (generator "gen_schematic.py")\n'
                + "\n".join(CUSTOM.values()) + "\n)\n")
    with open(os.path.join(here, "sym-lib-table"), "w") as f:
        f.write('(sym_lib_table\n  (version 7)\n  (lib (name "Cansat")(type "KiCad")'
                '(uri "${KIPRJMOD}/Cansat.kicad_sym")(options "")(descr "CanSat-Symbole"))\n)\n')
    with open(os.path.join(here, "fp-lib-table"), "w") as f:
        f.write('(fp_lib_table\n  (version 7)\n  (lib (name "Cansat")(type "KiCad")'
                '(uri "${KIPRJMOD}/Cansat.pretty")(options "")(descr "CanSat-Footprints (Teensy 4.1)"))\n)\n')
    pro = os.path.join(os.path.dirname(OUT), PROJECT + ".kicad_pro")
    if not os.path.exists(pro):
        with open(pro, "w") as f:
            f.write('{\n  "meta": {\n    "filename": "%s.kicad_pro",\n    "version": 3\n  }\n}\n' % PROJECT)
    print("geschrieben:", OUT)


if __name__ == "__main__":
    main()
