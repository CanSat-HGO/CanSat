#!/usr/bin/env python3
"""Erzeugt den Footprint Cansat:Teensy41 (hardware/Cansat.pretty/Teensy41.kicad_mod).

Nur die beiden aeusseren Stiftleisten (2 x 24 Pins, Raster 2,54 mm, Reihenabstand 15,24 mm),
Ansicht von oben, USB-Buchse oben. Die Padnamen sind die Pinbezeichnungen der PJRC-Pinout-Karte
und passen zu den Pinnummern des Symbols Cansat:Teensy41 (VIN, 3V3, GND, 0 ... 41).
Vor der Bestellung mit der Pinout-Karte von PJRC vergleichen.
"""
import os

LEFT = ["GND"] + [str(i) for i in range(0, 13)] + ["3V3"] + [str(i) for i in range(24, 33)]
RIGHT = ["VIN", "GND", "3V3"] + [str(i) for i in range(23, 12, -1)] + ["GND"] + [str(i) for i in range(41, 32, -1)]
assert len(LEFT) == 24 and len(RIGHT) == 24

PITCH = 2.54
ROW_X = 7.62          # halber Reihenabstand (15,24 mm)
W, H = 17.78, 60.96   # Platinenmasse des Teensy 4.1


def pad(name, x, y, first):
    shape = "rect" if first else "circle"
    return (f'  (pad "{name}" thru_hole {shape} (at {x:.3f} {y:.3f}) (size 1.7 1.7) (drill 1.0) '
            f'(layers "*.Cu" "*.Mask"))')


def rect(x0, y0, x1, y1, layer, width):
    return (f'  (fp_rect (start {x0:.3f} {y0:.3f}) (end {x1:.3f} {y1:.3f}) '
            f'(stroke (width {width}) (type solid)) (fill no) (layer "{layer}"))')


def text(kind, value, y, layer, hide=False):
    h = " (hide yes)" if hide else ""
    return (f'  (property "{kind}" "{value}" (at 0 {y:.2f} 0) (layer "{layer}"){h} '
            f'(effects (font (size 1 1) (thickness 0.15))))')


def main():
    y0 = -(len(LEFT) - 1) * PITCH / 2
    lines = ['(footprint "Teensy41"', '  (version 20241229)', '  (generator "gen_teensy_fp.py")',
             '  (layer "F.Cu")',
             '  (descr "Teensy 4.1, nur aeussere Stiftleisten, USB oben (PJRC-Pinout-Karte)")',
             '  (tags "Teensy 4.1 PJRC")',
             text("Reference", "REF**", -H / 2 - 1.5, "F.SilkS"),
             text("Value", "Teensy41", H / 2 + 1.5, "F.Fab"),
             text("Footprint", "", 0, "F.Fab", hide=True),
             '  (attr through_hole)',
             rect(-W / 2, -H / 2, W / 2, H / 2, "F.SilkS", 0.12),
             rect(-W / 2, -H / 2, W / 2, H / 2, "F.Fab", 0.1),
             rect(-W / 2 - 0.25, -H / 2 - 0.25 - 1.5, W / 2 + 0.25, H / 2 + 0.25, "F.CrtYd", 0.05),
             # USB-Buchse (steht 1,5 mm ueber)
             rect(-3.8, -H / 2 - 1.5, 3.8, -H / 2 + 4.0, "F.Fab", 0.1),
             '  (fp_text user "USB" (at 0 %.2f 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))'
             % (-H / 2 + 2.5)]
    for i, name in enumerate(LEFT):
        lines.append(pad(name, -ROW_X, y0 + i * PITCH, i == 0))
    for i, name in enumerate(RIGHT):
        lines.append(pad(name, ROW_X, y0 + i * PITCH, False))
    lines.append(")")
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Cansat.pretty")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "Teensy41.kicad_mod")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("geschrieben:", path)


if __name__ == "__main__":
    main()
