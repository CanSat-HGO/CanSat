#!/usr/bin/env python3
"""Web-Bodenstation: empfaengt die Telemetrie vom Waveshare USB-TO-LoRa-HF und
zeigt sie im Browser als Multiview (Karte, Diagramme, Verbindung, Werte, Log).

Benutzung:
    .venv/bin/python tools/web_station.py                    # Stick automatisch suchen
    .venv/bin/python tools/web_station.py -p /dev/cu.usbmodemXXXX
    .venv/bin/python tools/web_station.py --demo             # simulierter Flug (ohne Hardware)
    .venv/bin/python tools/web_station.py --replay data/flug_....csv --speed 5
    .venv/bin/python tools/web_station.py --lan              # auch fuer Handys im selben WLAN

Dann im Browser http://localhost:8080 oeffnen. Ctrl+C beendet.

Nur Python-Standardbibliothek + pyserial. Die Seite laedt Leaflet (Karte) und die
Kartenkacheln aus dem Internet; die Diagramme funktionieren auch offline.
"""
import argparse
import csv
import datetime
import json
import math
import os
import queue
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import serial
from serial.tools import list_ports

VALUE_KEYS = ["temp_c", "druck_hpa", "feuchte", "hoehe_m", "lat", "lon", "gps_hoehe_m", "sats", "freq_hz"]
FIELDS = ["empfangen", "zaehler", "ms"] + VALUE_KEYS
WAVESHARE_VID = 0x1A86  # WCH CH343 auf dem Waveshare-Stick
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")


CONFIG_H = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "include", "config.h")


def config_sf():
    """LORA_SF aus include/config.h (damit Stick und Teensy immer zusammenpassen)."""
    try:
        with open(CONFIG_H) as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 3 and parts[0] == "#define" and parts[1] == "LORA_SF":
                    return int(parts[2])
    except (OSError, ValueError):
        pass
    return None


def _at(ser, cmd, wait=0.8):
    ser.write((cmd + "\r\n").encode())
    end, out = time.time() + wait, b""
    while time.time() < end:
        out += ser.read(256)
    return out.decode(errors="replace")


def configure_stick(ser, sf, log=print):
    """Stellt den Spreading Factor des Waveshare-Sticks per AT-Befehl ein.
    '+++' schaltet zwischen Daten- und AT-Modus hin und her, deshalb erst pruefen,
    in welchem Modus der Stick ist. Gibt True zurueck, wenn der Stick danach auf sf steht."""
    ser.reset_input_buffer()
    r = _at(ser, "AT+SF?")
    if "+SF=" not in r:               # Datenmodus (die Zeile ging als Funkpaket raus) -> in AT-Modus
        _at(ser, "+++")
        r = _at(ser, "AT+SF?")
    if "+SF=" not in r:
        log(f"Stick antwortet nicht auf AT-Befehle, SF unverändert ({r.strip()!r})")
        return False
    current = int(r.split("+SF=")[1].split()[0])
    if current != sf:
        _at(ser, f"AT+SF={sf}")
        r = _at(ser, "AT+SF?")
        current = int(r.split("+SF=")[1].split()[0]) if "+SF=" in r else None
    _at(ser, "AT+EXIT", 1.0)
    ser.reset_input_buffer()
    if current == sf:
        log(f"Stick auf SF{sf} eingestellt (wie LORA_SF in config.h)")
        return True
    log(f"Stick: SF{sf} konnte nicht gesetzt werden (steht auf {current})")
    return False


def to_float(s):
    try:
        return float(s) if s.strip() else math.nan
    except ValueError:
        return math.nan


def in_range(v, lo, hi):
    return math.isnan(v) or lo <= v <= hi


def parse_line(line):
    """'12,24000,21.53,983.84,,12.4,53.143210,8.214560,15.2,7,440.5' -> dict,
    oder None bei ungueltiger Zeile. Das alte 6-Felder-Format wird auch akzeptiert."""
    parts = line.strip().split(",")
    if len(parts) not in (6, 11) or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    parts += [""] * (11 - len(parts))
    rec = {"zaehler": int(parts[0]), "ms": int(parts[1])}
    rec.update({k: to_float(v) for k, v in zip(VALUE_KEYS, parts[2:])})
    # Plausibilitaetscheck gegen beschaedigte/zusammengeklebte Zeilen
    checks = [("temp_c", -40, 85), ("druck_hpa", 300, 1100), ("feuchte", 0, 100),
              ("hoehe_m", -1000, 40000), ("lat", -90, 90), ("lon", -180, 180),
              ("gps_hoehe_m", -1000, 50000), ("sats", 0, 60), ("freq_hz", 0, 30000)]
    if not all(in_range(rec[k], lo, hi) for k, lo, hi in checks):
        return None
    return rec


WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
MAX_LOG = 300


# ---------------------------------------------------------------------------
# Zustand (thread-sicher)
# ---------------------------------------------------------------------------
class Station:
    def __init__(self, mode, csv_path=None):
        self.lock = threading.Lock()
        self.mode = mode                  # "serial" | "replay" | "demo"
        self.source = ""
        self.connected = False
        self.records = []                 # dicts mit "t" (Unix-Zeit) + Messwerten
        self.log = []                     # {"t", "kind", "text"}
        self.received = 0
        self.lost = 0
        self.rejected = 0
        self.restarts = 0
        self.sf = None                    # Spreading Factor, auf den der Stick gestellt wird
        self.last_counter = None
        self.started = time.time()
        self.qnh = {"state": "idle", "hpa": None, "tries": 0, "msg": ""}
        # Bergungspiepser: "on" = gewuenscht, "teensy" = vom Teensy bestaetigt (None = unbekannt)
        self.beep = {"state": "idle", "on": None, "teensy": None, "tries": 0, "msg": ""}
        self.beep_job = 0                 # nur der neueste Piepser-Auftrag sendet
        self.rx_event = threading.Event() # gesetzt bei jedem Datenpaket (= Teensy hoert gerade zu)
        self.csv_path = csv_path
        self.clients = []                 # Queues der verbundenen Browser (SSE)
        self.sender = None                # Funktion zum Senden an den Stick

    # --- Browser-Verbindungen -------------------------------------------
    def subscribe(self):
        q = queue.Queue(maxsize=1000)
        with self.lock:
            self.clients.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def broadcast(self, event):
        data = json.dumps(event, allow_nan=False, default=str)
        with self.lock:
            clients = list(self.clients)
        for q in clients:
            try:
                q.put_nowait(data)
            except queue.Full:
                pass

    # --- Daten ------------------------------------------------------------
    def add_log(self, kind, text):
        entry = {"t": time.time(), "kind": kind, "text": text}
        with self.lock:
            self.log.append(entry)
            del self.log[:-MAX_LOG]
        self.broadcast({"type": "log", **entry})

    def add_record(self, rec, ts):
        with self.lock:
            c = rec.get("zaehler")
            if c is not None and self.last_counter is not None:
                if c > self.last_counter + 1:
                    self.lost += c - self.last_counter - 1
                elif c < self.last_counter:
                    self.restarts += 1
            if c is not None:
                self.last_counter = c
            self.received += 1
            out = {"t": ts}
            for k in ["zaehler", "ms"] + VALUE_KEYS:
                v = rec.get(k)
                out[k] = None if v is None or (isinstance(v, float) and math.isnan(v)) else v
            self.records.append(out)
        self.broadcast({"type": "rec", "rec": out})

    def stats(self):
        with self.lock:
            last_t = self.records[-1]["t"] if self.records else None
            return {
                "mode": self.mode, "source": self.source, "connected": self.connected,
                "received": self.received, "lost": self.lost, "rejected": self.rejected,
                "restarts": self.restarts, "last_rx": last_t, "now": time.time(),
                "started": self.started, "qnh": dict(self.qnh), "beep": dict(self.beep),
                "csv": os.path.basename(self.csv_path) if self.csv_path else None,
                "can_send": self.sender is not None,
            }

    def snapshot(self):
        with self.lock:
            recs = list(self.records)
            log = list(self.log)
        return {"records": recs, "log": log, "stats": self.stats()}


# ---------------------------------------------------------------------------
# Datenquellen
# ---------------------------------------------------------------------------
class CsvWriter:
    def __init__(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        name = datetime.datetime.now().strftime("flug_%Y-%m-%d_%H-%M-%S.csv")
        self.path = os.path.abspath(os.path.join(DATA_DIR, name))
        self.f = open(self.path, "w", newline="")
        self.w = csv.writer(self.f)
        self.w.writerow(FIELDS)
        self.f.flush()

    def write(self, rec, ts):
        when = datetime.datetime.fromtimestamp(ts).isoformat(timespec="milliseconds")
        vals = rec.get
        self.w.writerow([when, vals("zaehler"), vals("ms"),
                         *("" if math.isnan(rec[k]) else rec[k] for k in VALUE_KEYS)])
        self.f.flush()


def handle_line(st, line, writer=None):
    if not line:
        return
    if line.startswith("ACK,QNH,"):
        hpa = line.split(",")[2]
        with st.lock:
            st.qnh.update(state="ok", msg=f"Teensy bestätigt {hpa} hPa")
        st.add_log("ack", line)
        return
    if line.startswith("ACK,BEEP,"):
        on = line.split(",")[2].strip() == "1"
        with st.lock:
            st.beep["teensy"] = on
            if st.beep["on"] == on:
                st.beep.update(state="ok", msg=f"Teensy: Piepser {'an' if on else 'aus'}")
        st.add_log("ack", line)
        return
    if line.startswith("ACK,"):
        st.add_log("ack", line)
        return
    rec = parse_line(line)
    if rec is None:
        with st.lock:
            st.rejected += 1
        st.add_log("bad", line)
        return
    ts = time.time()
    if writer:
        writer.write(rec, ts)
    st.add_record(rec, ts)
    st.add_log("rx", line)
    st.rx_event.set()


def find_stick():
    """Waveshare-Stick an seiner USB-Kennung finden (nicht irgendein USB-Geraet, z. B. den Teensy)."""
    for p in list_ports.comports():
        if p.vid == WAVESHARE_VID:
            return p.device
    return None


def run_serial(st, port, baud, stop, auto=False):
    writer = CsvWriter()
    st.csv_path = writer.path
    while not stop.is_set():
        if port is None:                      # beim Start kein Stick da: warten, bis er auftaucht
            port = find_stick()
            if port is None:
                st.connected = False
                st.add_log("err", "Waveshare-Stick nicht gefunden – eingesteckt? Neuer Versuch in 3 s")
                stop.wait(3)
                continue
            st.add_log("info", f"Stick gefunden: {port}")
        try:
            ser = serial.Serial(port, baud, timeout=0.2)
        except serial.SerialException as e:
            st.connected = False
            new = find_stick() if auto else None
            if new and new != port:
                st.add_log("info", f"Stick unter neuem Port gefunden: {new}")
                port = new
                continue
            st.add_log("err", f"Port {port} nicht verfügbar: {e} – neuer Versuch in 3 s")
            stop.wait(3)
            continue
        if st.sf:
            try:
                configure_stick(ser, st.sf, lambda m: st.add_log("info", m))
            except (serial.SerialException, OSError) as e:
                st.add_log("err", f"Stick-Einstellung fehlgeschlagen: {e}")
        st.connected = True
        st.source = port
        lock = threading.Lock()

        def send(text):
            with lock:
                ser.write(text.encode())
        st.sender = send
        st.add_log("info", f"Verbunden mit {port} @ {baud} Baud, speichere nach {writer.path}")
        buf = b""
        try:
            # vom Stick gepufferte Alt-Pakete verwerfen
            end = time.time() + 1.0
            while time.time() < end:
                ser.read(4096)
            while not stop.is_set():
                buf += ser.read(256)
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    handle_line(st, raw.decode(errors="replace").strip(), writer)
        except (serial.SerialException, OSError) as e:
            st.add_log("err", f"Verbindung verloren: {e} – neuer Versuch in 3 s")
        finally:
            st.sender = None
            st.connected = False
            try:
                ser.close()
            except Exception:
                pass
        stop.wait(3)


def run_replay(st, path, speed, stop):
    st.source = os.path.basename(path)
    st.connected = True
    rows = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            rec = {k: to_float(row.get(k) or "") for k in VALUE_KEYS}
            if "empfangen" in row:
                rec["zaehler"] = int(row["zaehler"])
                rec["ms"] = int(row["ms"])
                t = datetime.datetime.fromisoformat(row["empfangen"]).timestamp()
            else:  # SD-Karten-Datei: ~21 Zeilen/s -> auf ~2/s ausduennen
                t = int(row["ms"]) / 1000.0
                if rows and t - rows[-1][0] < 0.5:
                    continue
                rec["ms"] = int(row["ms"])
            rows.append((t, rec))
    st.add_log("info", f"Wiedergabe {path}: {len(rows)} Datensätze, {speed}× Geschwindigkeit")
    if not rows:
        return
    t_first, wall0 = rows[0][0], time.time()
    for i, (t, rec) in enumerate(rows):
        delay = wall0 + (t - t_first) / speed - time.time()
        if delay > 0 and stop.wait(delay):
            return
        rec.setdefault("zaehler", i)
        st.add_record(rec, time.time())
        st.add_log("rx", ",".join("" if (isinstance(v, float) and math.isnan(v)) else str(v)
                                  for v in [rec["zaehler"], rec.get("ms", "")] + [rec[k] for k in VALUE_KEYS]))
    st.add_log("info", "Wiedergabe beendet")


def run_demo(st, stop):
    """Simulierter CanSat-Flug: Aufstieg, Abwurf, Fallschirm, Wind-Drift."""
    st.source = "Simulation"
    st.connected = True
    st.add_log("info", "Demo-Modus: simulierter Flug (Start in 10 s, ~3 min)")
    lat0, lon0, qnh = 52.5200, 13.4050, 1013.25
    t0 = time.time()
    lat, lon, alt, counter, lost_every = lat0, lon0, 35.0, 0, 17
    while not stop.wait(1.0):
        t = time.time() - t0
        if t < 10:
            alt, vs = 35.0, 0.0
        elif t < 40:                       # Raketen-/Drohnenaufstieg
            alt = 35 + (t - 10) / 30 * 950
            vs = 950 / 30
        else:                              # Fallschirm ~9 m/s
            alt = max(35.0, 985 - (t - 40) * 9)
            vs = -9 if alt > 35 else 0
        if 10 < t and alt > 35.5:
            lat += 0.000018 * (1 + 0.3 * math.sin(t / 7))
            lon += 0.000032
        p = qnh * (1 - alt / 44330) ** 5.255 + 0.05 * math.sin(t)
        temp = 18 - alt * 0.0065 + 0.1 * math.sin(t / 3)
        sats = 0 if t < 4 else min(11, int(t / 2))
        fix = sats >= 4
        freq = math.nan if (int(t) % 9) < 2 else 440 + 25 * math.sin(t / 5) + (vs * 3 if vs else 0)
        counter += 1
        if counter % lost_every == 0:      # gelegentlich ein verlorenes Paket
            continue
        rec = {"zaehler": counter, "ms": int(t * 1000),
               "temp_c": round(temp, 2), "druck_hpa": round(p, 2), "feuchte": math.nan,
               "hoehe_m": round(alt + 0.4 * math.sin(t * 1.3), 1),
               "lat": round(lat, 6) if fix else math.nan, "lon": round(lon, 6) if fix else math.nan,
               "gps_hoehe_m": round(alt + 3 + math.sin(t / 2), 1) if fix else math.nan,
               "sats": float(sats), "freq_hz": round(freq, 1) if not math.isnan(freq) else math.nan}
        st.add_record(rec, time.time())
        st.add_log("rx", ",".join("" if (isinstance(v, float) and math.isnan(v)) else str(v)
                                  for v in [rec["zaehler"], rec["ms"]] + [rec[k] for k in VALUE_KEYS]))


def wait_rx_window(st, stop, timeout=2.5):
    """Bis kurz nach dem naechsten Datenpaket warten. Der Teensy hoert nur direkt nach seinem eigenen
    Paket auf Befehle; wer stur im festen Takt sendet, trifft bei 1 Paket/s immer dieselbe Stelle
    und kann so jedes Mal in die Sendezeit des Teensy fallen."""
    st.rx_event.clear()
    end = time.time() + timeout
    while not stop.is_set() and time.time() < end:
        if st.rx_event.wait(0.1):
            return True
    return False


def wait_for(cond, stop, timeout):
    end = time.time() + timeout
    while not stop.is_set() and time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def qnh_worker(st, hpa, stop, tries=8, every=2.5):
    with st.lock:
        st.qnh.update(state="sending", hpa=hpa, tries=0, msg="")
    for i in range(1, tries + 1):
        with st.lock:
            if st.qnh["state"] == "ok" and st.qnh["hpa"] == hpa:
                return
            sender = st.sender
            st.qnh["tries"] = i
        if sender is None:
            with st.lock:
                st.qnh.update(state="error", msg="Stick nicht verbunden")
            return
        wait_rx_window(st, stop)
        sender(f"QNH={hpa:.2f}\r\n")
        st.add_log("tx", f"QNH={hpa:.2f} (Versuch {i})")
        wait_for(lambda: st.qnh["state"] == "ok" and st.qnh["hpa"] == hpa, stop, every)
        if stop.is_set():
            return
    with st.lock:
        if st.qnh["state"] != "ok":
            st.qnh.update(state="error", msg=f"keine Bestätigung nach {tries} Versuchen")


def beep_worker(st, on, stop, tries=10, every=2.5):
    """Bergungspiepser per Funk schalten; wiederholen, bis der Teensy mit ACK,BEEP bestaetigt.
    Gesendet wird jeweils direkt nach einem Datenpaket (siehe wait_rx_window)."""
    with st.lock:
        st.beep_job += 1
        job = st.beep_job
        st.beep.update(state="sending", on=on, tries=0, msg="")
    for i in range(1, tries + 1):
        with st.lock:
            if st.beep_job != job:           # neuer Auftrag (erneut geklickt): dieser ist veraltet
                return
            if st.beep["state"] == "ok":
                return
            sender = st.sender
            st.beep["tries"] = i
        if sender is None:
            with st.lock:
                st.beep.update(state="error", msg="Stick nicht verbunden")
            return
        cmd = f"BEEP={1 if on else 0}"
        wait_rx_window(st, stop)
        if st.beep_job != job:
            return
        sender(cmd + "\r\n")
        st.add_log("tx", f"{cmd} (Versuch {i})")
        wait_for(lambda: st.beep_job != job or st.beep["state"] == "ok", stop, every)
        if stop.is_set():
            return
    with st.lock:
        if st.beep_job == job and st.beep["state"] != "ok":
            st.beep.update(state="error", msg=f"keine Bestätigung nach {tries} Versuchen")


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


def make_handler(st, stop):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # kein Request-Spam im Terminal
            pass

        def send_json(self, obj, code=200):
            body = json.dumps(obj, allow_nan=False, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/api/state":
                return self.send_json(st.snapshot())
            if path == "/api/events":
                return self.events()
            if path == "/download.csv":
                return self.download()
            if path == "/":
                path = "/index.html"
            name = os.path.normpath(path.lstrip("/"))
            full = os.path.join(WEB_DIR, name)
            if name.startswith("..") or not os.path.isfile(full):
                self.send_error(404)
                return
            with open(full, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPES.get(os.path.splitext(full)[1], "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path == "/api/beep":
                return self.post_beep()
            if self.path != "/api/qnh":
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                hpa = float(json.loads(self.rfile.read(length) or b"{}").get("hpa"))
            except (ValueError, TypeError, json.JSONDecodeError):
                return self.send_json({"error": "hpa fehlt"}, 400)
            if not 900 <= hpa <= 1100:
                return self.send_json({"error": "QNH muss zwischen 900 und 1100 hPa liegen"}, 400)
            if st.sender is None:
                return self.send_json({"error": "Stick nicht verbunden (Demo/Wiedergabe?)"}, 409)
            threading.Thread(target=qnh_worker, args=(st, hpa, stop), daemon=True).start()
            self.send_json({"ok": True})

        def post_beep(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                on = json.loads(self.rfile.read(length) or b"{}").get("on")
            except (ValueError, json.JSONDecodeError):
                on = None
            if not isinstance(on, bool):
                return self.send_json({"error": "on (true/false) fehlt"}, 400)
            if st.sender is None:
                return self.send_json({"error": "Stick nicht verbunden (Demo/Wiedergabe?)"}, 409)
            threading.Thread(target=beep_worker, args=(st, on, stop), daemon=True).start()
            self.send_json({"ok": True})

        def download(self):
            if not st.csv_path or not os.path.isfile(st.csv_path):
                self.send_error(404, "Keine Aufzeichnung (nur im Live-Modus)")
                return
            with open(st.csv_path, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(st.csv_path)}"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def events(self):
            """Server-Sent Events: neue Datensaetze/Logzeilen sofort, Status jede Sekunde."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = st.subscribe()
            last_status = 0.0
            try:
                while not stop.is_set():
                    try:
                        data = q.get(timeout=0.5)
                        self.wfile.write(f"data: {data}\n\n".encode())
                    except queue.Empty:
                        pass
                    if time.time() - last_status >= 1.0:
                        last_status = time.time()
                        self.wfile.write(f"data: {json.dumps({'type': 'status', 'stats': st.stats()}, default=str)}\n\n".encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                st.unsubscribe(q)

    return Handler


class QuietServer(ThreadingHTTPServer):
    """Wie ThreadingHTTPServer, aber ohne Traceback, wenn der Browser eine
    Verbindung schliesst (Seite neu geladen, Tab zu) - das ist harmlos."""
    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-p", "--port", help="serieller Port des Waveshare-Sticks")
    ap.add_argument("-b", "--baud", type=int, default=115200)
    ap.add_argument("--http-port", type=int, default=8080)
    ap.add_argument("--lan", action="store_true", help="auch im lokalen Netz erreichbar machen (Handy/Tablet)")
    ap.add_argument("--demo", action="store_true", help="simulierter Flug ohne Hardware")
    ap.add_argument("--replay", help="CSV (Bodenstation oder SD-Karte) abspielen")
    ap.add_argument("--sf", type=int, choices=range(7, 13),
                    help="Spreading Factor für den Stick (Standard: LORA_SF aus include/config.h)")
    ap.add_argument("--speed", type=float, default=1.0, help="Wiedergabe-Geschwindigkeit")
    args = ap.parse_args()

    stop = threading.Event()
    if args.demo:
        st = Station("demo")
        worker = threading.Thread(target=run_demo, args=(st, stop), daemon=True)
    elif args.replay:
        st = Station("replay")
        worker = threading.Thread(target=run_replay, args=(st, args.replay, args.speed, stop), daemon=True)
    else:
        port = args.port or find_stick()
        if not port:
            print("Waveshare-Stick nicht gefunden – warte, bis er eingesteckt wird "
                  "(oder mit -p den Port angeben, --demo zum Ausprobieren).")
        st = Station("serial")
        st.source = port
        st.sf = args.sf or config_sf()
        worker = threading.Thread(target=run_serial, args=(st, port, args.baud, stop, not args.port),
                                  daemon=True)

    host = "0.0.0.0" if args.lan else "127.0.0.1"
    try:
        server = QuietServer((host, args.http_port), make_handler(st, stop))
    except OSError as e:
        sys.exit(f"Port {args.http_port} belegt ({e}). Anderen Port mit --http-port wählen.")
    server.daemon_threads = True
    worker.start()

    print(f"Bodenstation läuft:  http://localhost:{args.http_port}")
    if args.lan:
        ip = lan_ip()
        if ip:
            print(f"Im lokalen Netz:     http://{ip}:{args.http_port}")
    print("Beenden mit Ctrl+C")
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.shutdown()
        if st.csv_path:
            print(f"\n{st.received} Pakete gespeichert in {st.csv_path}")


if __name__ == "__main__":
    main()
