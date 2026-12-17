#!/usr/bin/env python3
"""Erzeugt hardware/cansat.kicad_pcb: zwei Platinen fuer die CanSat-Dose (Cola-Dose, ~66 x 115 mm).

  Basisplatine   rund, Durchmesser 60 mm: 2S-LiPo-Anschluss, Schalter, 5-V- und 3,3-V-Regler,
                 LoRa-Modul RFM95W mit Antennenanschluss, Buzzer, Buchsenleiste zur Hauptplatine.
                 Unterseite komplett GND (nur Durchkontaktierungen).
  Hauptplatine   45 x 80 mm, steht senkrecht auf der Basis: Teensy 4.1, Sensor- und GPS-Anschluesse,
                 gewinkelte Stiftleiste unten (steckt in der Buchse der Basis).

Ablauf: Netzliste aus dem Schaltplan (kicad-cli), offizielle Footprints aus der KiCad-Bibliothek
laden und platzieren, Leiterbahnen mit einem einfachen Labyrinth-Router (A*, 0,2-mm-Raster,
2 Lagen) verlegen, GND-Flaechen auf beiden Lagen, Flaechen fuellen, speichern.

Aufruf (mit dem Python von KiCad):
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3 gen_pcb.py
Vorher gen_schematic.py und gen_teensy_fp.py ausfuehren.
"""
import heapq
import math
import os
import re
import subprocess
import sys
import tempfile

import numpy as np
import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_schematic as gs  # noqa: E402

KICAD = "/Applications/KiCad/KiCad.app/Contents"
FP_DIR = os.environ.get("KICAD_FOOTPRINTS", KICAD + "/SharedSupport/footprints")
CLI = KICAD + "/MacOS/kicad-cli"
OUT = os.path.join(HERE, "cansat.kicad_pcb")

MM = pcbnew.FromMM
G = 0.2            # Rastermass des Routers (mm)
CLR = 0.2          # Mindestabstand Kupfer-Kupfer (mm)
EDGE_CLR = 0.4     # Abstand zum Platinenrand (mm)
VIA_D, VIA_DRILL = 0.6, 0.3
W_SIGNAL, W_POWER, W_ANT = 0.25, 0.6, 1.0
POWER = {"VBAT", "VBAT_SW", "+5V", "+3V3_RF", "+3V3"}

# --- Platinen ---------------------------------------------------------------
BASE_C, BASE_R = (40.0, 50.0), 30.0          # Mittelpunkt und Radius der runden Basis
MAIN_O, MAIN_W, MAIN_H = (85.0, 20.0), 45.0, 80.0   # linke obere Ecke, Breite, Hoehe
SOCKET_Y = 3.0     # Buchsenleiste J6: Abstand der Pinreihe vom Basis-Mittelpunkt (y nach unten)

# Platzierung: Referenz -> (x, y, Drehung in Grad); Basis relativ zum Mittelpunkt,
# Hauptplatine relativ zur linken oberen Ecke. y zeigt nach unten (KiCad).
PLACE_BASE = {
    "J6": (-13.97, SOCKET_Y, 90),    # Buchse 1x12, Pin 1 links (x waechst mit der Pinnummer)
    "U3": (-2.0, -14.0, 180),        # RFM95W, ANT-Pad links oben
    "J2": (-16.0, -21.0, 0),         # Antenne: Pin 1 Draht, Pin 2 GND
    "C1": (-14.0, -13.0, 180),
    "C2": (-14.0, -10.0, 180),
    "BZ1": (11.0, -12.0, 0),
    "D1": (15.0, -21.0, 0),
    "Q1": (24.0, -4.0, 0),
    "R1": (17.0, -3.0, 0),
    "J1": (-3.0, 24.0, 0),           # 2S-LiPo, JST-PH
    "SW1": (-15.0, 17.0, 0),
    "U4": (-5.0, 13.0, 0),           # AMS1117-5.0
    "U2": (8.0, 13.0, 0),            # AMS1117-3.3
    "C7": (-6.0, 20.0, 0),
    "C8": (3.0, 20.0, 0),
    "C4": (16.0, 20.0, 0),
}
PLACE_MAIN = {
    "U1": (22.5, 35.0, 0),           # Teensy 4.1, USB oben
    "J7": (22.5 + 13.97, MAIN_H - 4.04, 270),  # gewinkelte Stiftleiste, Pins zeigen nach unten
    "J5": (3.0, 3.0, 90),            # GPS (Kabel zum Deckel)
    "C5": (4.0, 8.0, 0),
    "C6": (4.0, 11.0, 0),
    "J4": (41.0, 8.0, 0),            # ICS-43434 (weit weg vom SPI)
    "J3": (41.0, 30.0, 0),           # GY-BMP280
    "J8": (6.0, 40.0, 270),          # Qwiic-Buchse fuer BNO085 (Kabel), Oeffnung zum Rand
}


def strip(net):
    return net[1:] if net.startswith("/") else net


# --- Netzliste ----------------------------------------------------------------
def read_netlist():
    sch = os.path.join(HERE, "cansat.kicad_sch")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "cansat.net")
        subprocess.run([CLI, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", path, sch],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        text = open(path).read()
    fields = {}  # ref -> {Feldname: Wert} (fuer den Abgleich Platine <-> Schaltplan)
    comps = text[text.index("(components"):text.index("(libparts") if "(libparts" in text else None]
    cstarts = [m.start() for m in re.finditer(r'\(comp\s+\(ref "', comps)] + [len(comps)]
    for a, b in zip(cstarts, cstarts[1:]):
        body = comps[a:b]
        ref = re.search(r'\(ref "([^"]+)"\)', body).group(1)
        fields[ref] = {k: v.replace('\\"', '"') for k, v in
                       re.findall(r'\(field\s+\(name "([^"]+)"\)\s+"((?:[^"\\]|\\.)*)"\)', body)}
    pads = {}   # (ref, pin) -> netname
    text = text[text.index("(nets"):]
    starts = [m.start() for m in re.finditer(r'\(net\s+\(code "', text)] + [len(text)]
    for a, b in zip(starts, starts[1:]):
        body = text[a:b]
        name = re.search(r'\(name "([^"]*)"\)', body).group(1)
        for n in re.finditer(r'\(node\s+\(ref "([^"]+)"\)\s+\(pin "([^"]+)"\)', body):
            pads[(n.group(1), n.group(2))] = name
    return pads, fields


# --- Platine aufbauen ---------------------------------------------------------
def add_outline(board):
    c = pcbnew.PCB_SHAPE(board)
    c.SetShape(pcbnew.SHAPE_T_CIRCLE)
    c.SetLayer(pcbnew.Edge_Cuts)
    c.SetWidth(MM(0.1))
    c.SetCenter(pcbnew.VECTOR2I(MM(BASE_C[0]), MM(BASE_C[1])))
    c.SetEnd(pcbnew.VECTOR2I(MM(BASE_C[0] + BASE_R), MM(BASE_C[1])))
    board.Add(c)
    r = pcbnew.PCB_SHAPE(board)
    r.SetShape(pcbnew.SHAPE_T_RECT)
    r.SetLayer(pcbnew.Edge_Cuts)
    r.SetWidth(MM(0.1))
    r.SetStart(pcbnew.VECTOR2I(MM(MAIN_O[0]), MM(MAIN_O[1])))
    r.SetEnd(pcbnew.VECTOR2I(MM(MAIN_O[0] + MAIN_W), MM(MAIN_O[1] + MAIN_H)))
    board.Add(r)
    for x, y, txt in [(BASE_C[0], BASE_C[1], "CanSat Basis"),
                      (MAIN_O[0] + MAIN_W / 2, MAIN_O[1] + MAIN_H - 10, "CanSat Hauptplatine")]:
        t = pcbnew.PCB_TEXT(board)
        t.SetText(txt)
        t.SetLayer(pcbnew.B_SilkS)
        t.SetMirrored(True)
        t.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
        t.SetTextSize(pcbnew.VECTOR2I(MM(1.2), MM(1.2)))
        t.SetTextThickness(MM(0.18))
        board.Add(t)


def place_footprints(board, padnets, fields):
    parts = {p[0]: p for p in gs.PARTS if not p[0].startswith("#")}
    nets = {}

    def net(name):
        if name not in nets:
            ni = pcbnew.NETINFO_ITEM(board, name)
            board.Add(ni)
            nets[name] = ni
        return nets[name]

    for board_name, table, origin in [("base", PLACE_BASE, BASE_C), ("main", PLACE_MAIN, MAIN_O)]:
        for ref in gs.BOARD[board_name]:
            lib, name = gs.FOOTPRINTS[ref].split(":")
            libdir = os.path.join(HERE, "Cansat.pretty") if lib == "Cansat" else \
                os.path.join(FP_DIR, lib + ".pretty")
            fp = pcbnew.FootprintLoad(libdir, name)
            if fp is None:
                raise SystemExit(f"Footprint {lib}:{name} nicht gefunden")
            fp.SetFPID(pcbnew.LIB_ID(lib, name))
            fp.SetReference(ref)
            fp.SetValue(parts[ref][3])
            fp.SetPath(pcbnew.KIID_PATH("/" + gs.symbol_uuid(ref)))
            fp.SetSheetname("Root")
            fp.SetSheetfile("cansat.kicad_sch")
            for k, v in fields.get(ref, {}).items():
                if k in ("Footprint", "Value", "Reference"):
                    continue
                fp.SetField(k, v)
                fp.GetField(k).SetVisible(False)
            x, y, rot = table[ref]
            board.Add(fp)
            fp.SetPosition(pcbnew.VECTOR2I(MM(origin[0] + x), MM(origin[1] + y)))
            fp.SetOrientationDegrees(rot)
            for pad in fp.Pads():
                key = (ref, pad.GetNumber())
                if key in padnets:
                    pad.SetNet(net(padnets[key]))
    return nets


def tidy_silk(board):
    """Bestueckungsdruck: Stiftleiste J7 ragt ueber den Rand (gewollt), dort keinen Druck;
    Referenzen am Rand nach innen schieben."""
    fp = board.FindFootprintByReference("J7")
    edge = MM(MAIN_O[1] + MAIN_H - 0.3)
    for g in list(fp.GraphicalItems()):
        if g.GetLayer() == pcbnew.F_SilkS and g.GetBoundingBox().GetBottom() > edge:
            fp.Remove(g)
    ref = fp.Reference()
    ref.SetPosition(pcbnew.VECTOR2I(MM(MAIN_O[0] + MAIN_W / 2 + 18), MM(MAIN_O[1] + MAIN_H - 7)))
    for r, dx in (("C1", -3.4), ("C2", -3.4), ("C5", 3.4), ("C6", 3.4)):
        f = board.FindFootprintByReference(r)
        p = f.GetPosition()
        f.Reference().SetPosition(pcbnew.VECTOR2I(p.x + MM(dx), p.y))
        f.Reference().SetTextAngleDegrees(0)
    j5 = board.FindFootprintByReference("J5")
    j5.Reference().SetPosition(pcbnew.VECTOR2I(MM(MAIN_O[0] + 7), MM(MAIN_O[1] + 5.8)))


def pad_pos(board, ref, num):
    for pad in board.FindFootprintByReference(ref).Pads():
        if pad.GetNumber() == num:
            p = pad.GetPosition()
            return p.x / 1e6, p.y / 1e6
    raise KeyError((ref, num))


def check_connector_order(board):
    """Pin n der Stiftleiste (Hauptplatine) muss in Pin n der Buchse (Basis) stecken.

    Die Hauptplatine steht senkrecht, Bestueckungsseite zeigt zur Funkseite der Basis (-y).
    Von vorne gesehen ist ihr +x die rechte Hand des Betrachters = -x der Basis (Draufsicht).
    Also: Pinnummern laufen auf der Hauptplatine nach -x, auf der Basis nach +x."""
    m1, m12 = pad_pos(board, "J7", "1"), pad_pos(board, "J7", "12")
    b1, b12 = pad_pos(board, "J6", "1"), pad_pos(board, "J6", "12")
    assert m1[0] > m12[0] and abs(m1[1] - m12[1]) < 1e-6, (m1, m12)
    assert b1[0] < b12[0] and abs(b1[1] - b12[1]) < 1e-6, (b1, b12)
    # Mitte der Leiste = Mitte der Hauptplatine = Mitte der Basis
    assert abs((m1[0] + m12[0]) / 2 - (MAIN_O[0] + MAIN_W / 2)) < 1e-6
    assert abs((b1[0] + b12[0]) / 2 - BASE_C[0]) < 1e-6


# --- Router -------------------------------------------------------------------
def disk(radius_mm):
    r = int(math.ceil(radius_mm / G))
    return [(dy, dx) for dy in range(-r, r + 1) for dx in range(-r, r + 1)
            if (dx * dx + dy * dy) * G * G <= radius_mm * radius_mm + 1e-9]


def dilate(mask, radius_mm):
    out = np.zeros_like(mask)
    h, w = mask.shape
    for dy, dx in disk(radius_mm):
        ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
        xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
        out[yd, xd] |= mask[ys, xs]
    return out


class Router:
    def __init__(self, board, name, x0, y0, x1, y1, inside, bottom_cost):
        self.board, self.name = board, name
        self.x0, self.y0 = x0, y0
        self.W = int(round((x1 - x0) / G)) + 1
        self.H = int(round((y1 - y0) / G)) + 1
        self.inside = inside            # f(x, y, margin) -> bool
        self.layer_cost = (1.0, bottom_cost)
        self.cop = np.zeros((2, self.H, self.W), dtype=np.int32)   # 0 frei, >0 Netzcode, -1 ohne Netz
        self.pad_cells = {}
        self.tracks = []
        ys = self.y0 + np.arange(self.H)[:, None] * G
        xs = self.x0 + np.arange(self.W)[None, :] * G
        self.X, self.Y = np.broadcast_to(xs, (self.H, self.W)), np.broadcast_to(ys, (self.H, self.W))
        self.edge_cache = {}

    def xy(self, r, c):
        return self.x0 + c * G, self.y0 + r * G

    def edge_ok(self, margin):
        key = round(margin, 3)
        if key not in self.edge_cache:
            self.edge_cache[key] = self.inside(self.X, self.Y, EDGE_CLR + margin)
        return self.edge_cache[key]

    def mark(self, layers, mask, code):
        for L in layers:
            cur = self.cop[L]
            free = cur == 0
            cur[mask & free] = code
            cur[mask & ~free & (cur != code)] = -1

    def add_pad(self, pad):
        net = pad.GetNetCode() if pad.GetNetname() else 0
        code = net if net > 0 else -1
        layers = []
        if pad.IsOnLayer(pcbnew.F_Cu):
            layers.append(0)
        if pad.IsOnLayer(pcbnew.B_Cu):
            layers.append(1)
        if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
            layers, code = [0, 1], -1
        p = pad.GetPosition()
        cx, cy = p.x / 1e6, p.y / 1e6
        if pad.GetShape(pcbnew.F_Cu) == pcbnew.PAD_SHAPE_CIRCLE or pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
            rad = max(pad.GetSize(pcbnew.F_Cu).x, pad.GetDrillSize().x) / 2e6
            mask = (self.X - cx) ** 2 + (self.Y - cy) ** 2 <= rad * rad
        else:
            bb = pad.GetBoundingBox()
            mask = ((self.X >= bb.GetX() / 1e6) & (self.X <= bb.GetRight() / 1e6) &
                    (self.Y >= bb.GetY() / 1e6) & (self.Y <= bb.GetBottom() / 1e6))
        if not mask.any():
            r, c = int(round((cy - self.y0) / G)), int(round((cx - self.x0) / G))
            mask = np.zeros_like(mask)
            mask[r, c] = True
        self.mark(layers, mask, code)
        if code > 0:
            cells = [(L, int(r), int(c)) for L in layers for r, c in zip(*np.nonzero(mask))]
            self.pad_cells[pkey(pad)] = cells

    def add_segment(self, L, a, b, half, code):
        (xa, ya), (xb, yb) = a, b
        dx, dy = xb - xa, yb - ya
        ll = dx * dx + dy * dy
        if ll == 0:
            t = 0.0
            d2 = (self.X - xa) ** 2 + (self.Y - ya) ** 2
        else:
            t = np.clip(((self.X - xa) * dx + (self.Y - ya) * dy) / ll, 0, 1)
            d2 = (self.X - xa - t * dx) ** 2 + (self.Y - ya - t * dy) ** 2
        self.mark([L], d2 <= half * half + 1e-9, code)

    def blocked(self, code, half):
        """Zellen, auf denen die Mittellinie einer Bahn mit halber Breite 'half' nicht liegen darf."""
        res = []
        for L in (0, 1):
            other = (self.cop[L] != 0) & (self.cop[L] != code)
            b = dilate(other, half + CLR + G * 0.75) | ~self.edge_ok(half)
            res.append(b)
        return res

    def route(self, code, half, sources, is_target, allow_layers=(0, 1), via_goal=False):
        """A* vom Quell-Kupfer zu Zielzellen. Liefert Liste von (L, r, c) oder None."""
        blk = self.blocked(code, half)
        vb = self.blocked(code, VIA_D / 2)
        via_ok = ~(vb[0] | vb[1])
        own = [self.cop[L] == code for L in (0, 1)]
        H, W = self.H, self.W
        goal = None
        tr, tc = is_target("center")
        start = {}
        heap = []
        for L, r, c in sources:
            if L in allow_layers:
                k = (L, r, c)
                start[k] = 0.0
                heapq.heappush(heap, (math.hypot(r - tr, c - tc), 0.0, k))
        dist = dict(start)
        prev = {}
        steps = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
                 (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414)]
        visited = set()
        while heap:
            _, d, k = heapq.heappop(heap)
            if k in visited:
                continue
            visited.add(k)
            L, r, c = k
            if via_goal:
                if L == 0 and via_ok[r, c] and k not in start:
                    goal = k
                    break
            elif is_target(k) and k not in start:
                goal = k
                break
            lc = self.layer_cost[L]
            for dr, dc, w in steps:
                nr, nc = r + dr, c + dc
                if not (0 <= nr < H and 0 <= nc < W):
                    continue
                if blk[L][nr, nc] and not own[L][nr, nc]:
                    continue
                if dr and dc and ((blk[L][r + dr, c] and not own[L][r + dr, c]) or
                                  (blk[L][r, c + dc] and not own[L][r, c + dc])):
                    continue
                nk = (L, nr, nc)
                nd = d + w * lc
                if nd < dist.get(nk, 1e18):
                    dist[nk] = nd
                    prev[nk] = k
                    heapq.heappush(heap, (nd + math.hypot(nr - tr, nc - tc), nd, nk))
            if len(allow_layers) == 2 and via_ok[r, c]:
                nk = (1 - L, r, c)
                nd = d + 12.0
                if nd < dist.get(nk, 1e18):
                    dist[nk] = nd
                    prev[nk] = k
                    heapq.heappush(heap, (nd + math.hypot(r - tr, c - tc), nd, nk))
        if goal is None:
            return None
        path = [goal]
        while path[-1] in prev:
            path.append(prev[path[-1]])
        return path[::-1]

    def commit(self, code, half, path, start_xy=None, end_via=False):
        """Pfad in Segmente (gerade Stuecke) und Durchkontaktierungen umwandeln."""
        segs, vias = [], []
        run = [path[0]]
        for k in path[1:]:
            if k[0] != run[-1][0]:
                segs.append(run)
                vias.append(k[1:])
                run = [k]
            else:
                run.append(k)
        segs.append(run)
        if end_via:
            vias.append(path[-1][1:])
        out = []
        for run in segs:
            L = run[0][0]
            pts = [self.xy(r, c) for _, r, c in run]
            corners = [pts[0]]
            for i in range(1, len(pts) - 1):
                d1 = (round((pts[i][0] - pts[i - 1][0]) / G), round((pts[i][1] - pts[i - 1][1]) / G))
                d2 = (round((pts[i + 1][0] - pts[i][0]) / G), round((pts[i + 1][1] - pts[i][1]) / G))
                if d1 != d2:
                    corners.append(pts[i])
            if len(pts) > 1:
                corners.append(pts[-1])
            for a, b in zip(corners, corners[1:]):
                out.append((L, a, b))
        if start_xy is not None:
            L0, r0, c0 = path[0]
            out.insert(0, (L0, start_xy, self.xy(r0, c0)))
        for L, a, b in out:
            if a != b:
                self.add_segment(L, a, b, half, code)
                self.tracks.append(("seg", L, a, b, half * 2, code))
        for r, c in vias:
            x, y = self.xy(r, c)
            for L in (0, 1):
                self.add_segment(L, (x, y), (x, y), VIA_D / 2, code)
            self.tracks.append(("via", None, (x, y), None, VIA_D, code))


def pkey(pad):
    p = pad.GetPosition()
    return (pad.GetParentFootprint().GetReference(), pad.GetNumber(), p.x, p.y)


def width_for(netname):
    n = strip(netname)
    if n == "ANT":
        return W_ANT
    if n in POWER:
        return W_POWER
    return W_SIGNAL


def route_board(board, name, footprints, rect, inside, bottom_cost, gnd_code, order_hint=()):
    x0, y0, x1, y1 = rect
    pads = [p for fp in footprints for p in fp.Pads()]
    by_net = {}
    for p in pads:
        if p.GetNetCode() > 0:
            by_net.setdefault(p.GetNetCode(), []).append(p)
    nets = [n for n, ps in by_net.items() if n != gnd_code and len(ps) > 1]

    def span(n):
        xs = [p.GetPosition().x for p in by_net[n]]
        ys = [p.GetPosition().y for p in by_net[n]]
        return max(xs) - min(xs) + max(ys) - min(ys)

    def prio(n):
        nm = strip(board.FindNet(n).GetNetname())
        return (0 if nm == "ANT" else 1 if nm in POWER else 2, span(n))

    order = sorted(nets, key=prio)
    for attempt in range(12):
        rt = Router(board, name, x0, y0, x1, y1, inside, bottom_cost)
        for p in pads:
            rt.add_pad(p)
        failed = None
        for n in order:
            half = width_for(board.FindNet(n).GetNetname()) / 2
            ps = sorted(by_net[n], key=lambda p: (p.GetPosition().x, p.GetPosition().y))
            tree = [ps[0]]
            rest = ps[1:]
            tree_mask = np.zeros((2, rt.H, rt.W), dtype=bool)
            for L, r, c in rt.pad_cells[pkey(ps[0])]:
                tree_mask[L, r, c] = True
            while rest:
                def dist_to_tree(p):
                    return min((p.GetPosition().x - q.GetPosition().x) ** 2 +
                               (p.GetPosition().y - q.GetPosition().y) ** 2 for q in tree)
                rest.sort(key=dist_to_tree)
                p = rest.pop(0)
                near = min(tree, key=lambda q: (p.GetPosition().x - q.GetPosition().x) ** 2 +
                           (p.GetPosition().y - q.GetPosition().y) ** 2)
                tx = (near.GetPosition().y / 1e6 - rt.y0) / G, (near.GetPosition().x / 1e6 - rt.x0) / G

                def is_target(k, tx=tx):
                    if k == "center":
                        return tx
                    return tree_mask[k]
                path = rt.route(n, half, rt.pad_cells[pkey(p)], is_target)
                if path is None:
                    failed = n
                    break
                pp = p.GetPosition()
                before = rt.cop == n
                rt.commit(n, half, path, start_xy=(pp.x / 1e6, pp.y / 1e6))
                # nur wirklich verbundenes Kupfer zaehlt zum Baum (nicht die uebrigen Pads des Netzes)
                tree_mask |= (rt.cop == n) & ~before
                for L, r, c in rt.pad_cells[pkey(p)]:
                    tree_mask[L, r, c] = True
                tree.append(p)
            if failed:
                break
        if not failed:
            break
        nm = board.FindNet(failed).GetNetname()
        print(f"  {name}: Netz {nm} nicht verlegbar, neuer Versuch mit diesem Netz zuerst")
        order.remove(failed)
        order.insert(0, failed)
    else:
        raise SystemExit(f"{name}: Routing fehlgeschlagen")
    # SMD-GND-Pads: kurze Bahn zu einer Durchkontaktierung in die GND-Flaeche unten
    half = W_POWER / 2
    for p in by_net.get(gnd_code, []):
        if p.GetAttribute() != pcbnew.PAD_ATTRIB_SMD:
            continue
        path = rt.route(gnd_code, half, rt.pad_cells[pkey(p)], lambda k: (0, 0) if k == "center" else False,
                        allow_layers=(0,), via_goal=True)
        if path is None:
            print(f"  {name}: keine GND-Durchkontaktierung fuer {p.GetParentFootprint().GetReference()}"
                  f" Pad {p.GetNumber()}")
            continue
        pp = p.GetPosition()
        # Durchkontaktierung moeglichst nah: Pfad nur bis zur ersten freien Zelle
        rt.commit(gnd_code, half, path, start_xy=(pp.x / 1e6, pp.y / 1e6), end_via=True)
    # zusaetzliche GND-Durchkontaktierungen (Naht zwischen oberer und unterer GND-Flaeche)
    vb = rt.blocked(gnd_code, VIA_D / 2 + 0.3)
    free = ~(vb[0] | vb[1])
    step = int(round(5.0 / G))
    for r in range(step // 2, rt.H, step):
        for c in range(step // 2, rt.W, step):
            if free[r, c]:
                x, y = rt.xy(r, c)
                for L in (0, 1):
                    rt.add_segment(L, (x, y), (x, y), VIA_D / 2, gnd_code)
                rt.tracks.append(("via", None, (x, y), None, VIA_D, gnd_code))
                vb = rt.blocked(gnd_code, VIA_D / 2 + 0.3)
                free = ~(vb[0] | vb[1])
    return rt.tracks


def emit_tracks(board, tracks):
    layers = (pcbnew.F_Cu, pcbnew.B_Cu)
    for kind, L, a, b, w, code in tracks:
        net = board.FindNet(code)
        if kind == "seg":
            t = pcbnew.PCB_TRACK(board)
            t.SetStart(pcbnew.VECTOR2I(MM(a[0]), MM(a[1])))
            t.SetEnd(pcbnew.VECTOR2I(MM(b[0]), MM(b[1])))
            t.SetWidth(MM(w))
            t.SetLayer(layers[L])
        else:
            t = pcbnew.PCB_VIA(board)
            t.SetPosition(pcbnew.VECTOR2I(MM(a[0]), MM(a[1])))
            t.SetWidth(MM(VIA_D))
            t.SetDrill(MM(VIA_DRILL))
            t.SetViaType(pcbnew.VIATYPE_THROUGH)
            t.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        t.SetNet(net)
        board.Add(t)


def add_zone(board, net, layer, points):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNet(net)
    z.SetIsRuleArea(False)
    z.SetLocalClearance(MM(0.3))
    z.SetMinThickness(MM(0.25))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THT_THERMAL)  # SMD-Pads voll angebunden
    z.SetThermalReliefGap(MM(0.3))
    z.SetThermalReliefSpokeWidth(MM(0.4))
    ol = z.Outline()
    ol.NewOutline()
    for x, y in points:
        ol.Append(MM(x), MM(y))
    board.Add(z)


def main():
    padnets, fields = read_netlist()
    board = pcbnew.BOARD()
    board.SetCopperLayerCount(2)
    ds = board.GetDesignSettings()
    nc = ds.m_NetSettings.GetDefaultNetclass()
    nc.SetClearance(MM(CLR))
    nc.SetTrackWidth(MM(W_SIGNAL))
    nc.SetViaDiameter(MM(VIA_D))
    nc.SetViaDrill(MM(VIA_DRILL))
    ds.m_CopperEdgeClearance = MM(0.3)
    add_outline(board)
    place_footprints(board, padnets, fields)
    tidy_silk(board)
    check_connector_order(board)
    gnd = board.FindNet("/GND")
    gnd_code = gnd.GetNetCode()

    bx, by, R = BASE_C[0], BASE_C[1], BASE_R

    def in_circle(x, y, m):
        return (x - bx) ** 2 + (y - by) ** 2 <= (R - m) ** 2

    def in_rect(x, y, m):
        return ((x >= MAIN_O[0] + m) & (x <= MAIN_O[0] + MAIN_W - m) &
                (y >= MAIN_O[1] + m) & (y <= MAIN_O[1] + MAIN_H - m))

    fps = {fp.GetReference(): fp for fp in board.GetFootprints()}
    print("Basisplatine routen ...")
    t_base = route_board(board, "Basis", [fps[r] for r in gs.BOARD["base"]],
                         (bx - R, by - R, bx + R, by + R), in_circle, 6.0, gnd_code)
    print("Hauptplatine routen ...")
    t_main = route_board(board, "Haupt", [fps[r] for r in gs.BOARD["main"]],
                         (MAIN_O[0], MAIN_O[1], MAIN_O[0] + MAIN_W, MAIN_O[1] + MAIN_H), in_rect, 1.5, gnd_code)
    emit_tracks(board, t_base + t_main)

    circle = [(bx + (R + 1) * math.cos(a * math.pi / 36), by + (R + 1) * math.sin(a * math.pi / 36))
              for a in range(72)]
    rect = [(MAIN_O[0] - 1, MAIN_O[1] - 1), (MAIN_O[0] + MAIN_W + 1, MAIN_O[1] - 1),
            (MAIN_O[0] + MAIN_W + 1, MAIN_O[1] + MAIN_H + 1), (MAIN_O[0] - 1, MAIN_O[1] + MAIN_H + 1)]
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        add_zone(board, gnd, layer, circle)
        add_zone(board, gnd, layer, rect)
    board.Save(OUT)
    # Flaechen fuellen und DRC: der ZONE_FILLER stuerzt ausserhalb der KiCad-Oberflaeche ab,
    # kicad-cli kann beides.
    rpt = os.path.join(HERE, "drc.rpt")
    subprocess.run([CLI, "pcb", "drc", "--refill-zones", "--save-board", "--schematic-parity",
                    "--severity-all", "-o", rpt, OUT], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("geschrieben:", OUT, "| DRC-Bericht:", rpt)
    summarize_drc(rpt)


def on_base(x, y):
    return (x - BASE_C[0]) ** 2 + (y - BASE_C[1]) ** 2 <= (BASE_R + 2) ** 2


def summarize_drc(rpt):
    """Fasst den DRC-Bericht zusammen. Offene Verbindungen zwischen Basis und Hauptplatine sind
    gewollt: sie laufen ueber den Steckverbinder J6/J7, den der DRC nicht als Verbindung kennt."""
    text = open(rpt).read()
    blocks = re.split(r"\n(?=\[)", text)
    counts, cross = {}, 0
    for b in blocks:
        m = re.match(r"\[(\w+)\]", b)
        if not m:
            continue
        kind = m.group(1)
        pts = [(float(x), float(y)) for x, y in re.findall(r"@\(([-\d.]+) mm, ([-\d.]+) mm\)", b)]
        if kind == "unconnected_items" and len(pts) == 2 and on_base(*pts[0]) != on_base(*pts[1]):
            cross += 1
            continue
        counts[kind] = counts.get(kind, 0) + 1
    print(f"DRC: {cross} gewollte offene Verbindungen ueber den Steckverbinder J6/J7")
    for k, v in sorted(counts.items()):
        print(f"DRC: {v} x {k}")


if __name__ == "__main__":
    main()
