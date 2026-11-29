"""
TriTrack - Tricycle Fare Computation and Trip Logging System for TODA Operators
Website + SQLite database, using ONLY Python's built-in modules (no Flask, nothing to install).

Run:   python app.py     then open  http://127.0.0.1:5000
Stop:  press Ctrl+C in the terminal
"""
import html
import json
import os
import re
import sqlite3
import webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote_plus, urlparse

DB_PATH = os.environ.get("TRITRACK_DB_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "tritrack.db"))
HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "5000"))


# =====================================================================
#  MODELS  (Driver, Trip, RegularTrip, SpecialTrip)
# =====================================================================
class Driver:
    """A TODA tricycle driver."""

    def __init__(self, driver_id, name, body_number, plate_number):
        self.driver_id = driver_id
        self.name = name.strip()
        self.body_number = body_number.strip()
        self.plate_number = plate_number.strip().upper()

    def __str__(self):
        return f"{self.driver_id} {self.name} (Body {self.body_number}, {self.plate_number})"

    def to_dict(self):
        return {"driver_id": self.driver_id, "name": self.name,
                "body_number": self.body_number, "plate_number": self.plate_number}

    @classmethod
    def from_dict(cls, d):
        return cls(d["driver_id"], d["name"], d["body_number"], d["plate_number"])


class Trip:
    """Base class for a trip. Subclasses override compute_fare()."""

    trip_type = "Base"

    def __init__(self, trip_id, date, driver_id, origin, destination,
                 distance_km, passengers, waiting_time=0, fare=0.0):
        self.trip_id = trip_id
        self.date = self._check_date(date)
        self.driver_id = driver_id
        self.origin = str(origin).strip()
        self.destination = str(destination).strip()
        try:
            self.distance_km = float(distance_km)
            self.passengers = int(passengers)
            self.waiting_time = float(waiting_time or 0)
        except (TypeError, ValueError):
            raise ValueError("Distance, passengers and waiting time must be numbers.")
        self.fare = float(fare)
        if self.distance_km <= 0:
            raise ValueError("Distance must be greater than 0 km.")
        if self.passengers < 1:
            raise ValueError("There must be at least 1 passenger.")
        if self.waiting_time < 0:
            raise ValueError("Waiting time cannot be negative.")
        if not self.origin or not self.destination:
            raise ValueError("Enter both origin and destination.")

    @staticmethod
    def _check_date(value):
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except (ValueError, TypeError):
            raise ValueError("Pick a valid date (YYYY-MM-DD).")
        return value

    def compute_fare(self, matrix):
        raise NotImplementedError("Use RegularTrip or SpecialTrip.")

    def __str__(self):
        return (f"{self.trip_id} {self.date} {self.driver_id} {self.origin} -> "
                f"{self.destination} {self.distance_km:g}km {self.trip_type} P{self.fare:.2f}")

    def to_dict(self):
        return {"trip_id": self.trip_id, "date": self.date, "driver_id": self.driver_id,
                "origin": self.origin, "destination": self.destination,
                "distance_km": self.distance_km, "passengers": self.passengers,
                "trip_type": self.trip_type, "fare": self.fare, "waiting_time": self.waiting_time}


class RegularTrip(Trip):
    """Shared ride: (base fare + extra km x per-km rate) x passengers."""

    trip_type = "Regular"

    def compute_fare(self, matrix):
        extra_km = max(0.0, self.distance_km - matrix.get_rate("base_distance_km"))
        per_passenger = matrix.get_rate("base_fare") + extra_km * matrix.get_rate("per_km_rate")
        self.fare = round(per_passenger * self.passengers, 2)
        return self.fare


class SpecialTrip(Trip):
    """Exclusive ride: km x special rate (at least the base fare) + waiting time."""

    trip_type = "Special"
    WAITING_RATE_PER_MIN = 1.0

    def compute_fare(self, matrix):
        ride = max(matrix.get_rate("base_fare"), self.distance_km * matrix.get_rate("special_rate"))
        self.fare = round(ride + self.waiting_time * self.WAITING_RATE_PER_MIN, 2)
        return self.fare


def make_trip(trip_type, **kwargs):
    """Build the right Trip subclass from the trip type text."""
    kind = str(trip_type).strip().lower()
    if kind in ("regular", "r"):
        return RegularTrip(**kwargs)
    if kind in ("special", "s"):
        return SpecialTrip(**kwargs)
    raise ValueError("Trip type must be Regular or Special.")


# =====================================================================
#  FARE MATRIX
# =====================================================================
DEFAULT_MATRIX = {"base_fare": 15.0, "base_distance_km": 1.0, "per_km_rate": 5.0, "special_rate": 12.0}


class FareMatrix:
    """All fare rates live here (sample values, editable)."""

    def __init__(self):
        self._rates = dict(DEFAULT_MATRIX)

    def load_matrix(self, data):
        for key in DEFAULT_MATRIX:
            if key in data:
                self.update_rate(key, data[key])

    def update_rate(self, name, value):
        if name not in DEFAULT_MATRIX:
            raise KeyError(f"Unknown rate '{name}'.")
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError("Rates must be numbers.")
        if value < 0:
            raise ValueError("Rates cannot be negative.")
        self._rates[name] = value

    def get_rate(self, name):
        return self._rates[name]


# =====================================================================
#  DATABASE + TRIP LOGGER  (SQLite)
# =====================================================================
SCHEMA = """
CREATE TABLE IF NOT EXISTS drivers (
    driver_id TEXT PRIMARY KEY, name TEXT NOT NULL,
    body_number TEXT NOT NULL UNIQUE, plate_number TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS trips (
    trip_id TEXT PRIMARY KEY, date TEXT NOT NULL,
    driver_id TEXT NOT NULL REFERENCES drivers(driver_id),
    origin TEXT NOT NULL, destination TEXT NOT NULL,
    distance_km REAL NOT NULL CHECK (distance_km > 0),
    passengers INTEGER NOT NULL CHECK (passengers >= 1),
    trip_type TEXT NOT NULL CHECK (trip_type IN ('Regular','Special')),
    waiting_time REAL NOT NULL DEFAULT 0, fare REAL NOT NULL);
CREATE TABLE IF NOT EXISTS fare_matrix (name TEXT PRIMARY KEY, value REAL NOT NULL);
"""


class TripLogger:
    def __init__(self, path=DB_PATH):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        with self.conn:
            self.conn.executescript(SCHEMA)
            for name, value in DEFAULT_MATRIX.items():
                self.conn.execute("INSERT OR IGNORE INTO fare_matrix VALUES (?, ?)", (name, value))
        self.fare_matrix = FareMatrix()
        self.fare_matrix.load_matrix({r["name"]: r["value"] for r in self.conn.execute("SELECT * FROM fare_matrix")})

    def close(self):
        self.conn.close()

    def _next_id(self, table, column, prefix, width):
        rows = self.conn.execute(f"SELECT {column} FROM {table}").fetchall()
        nums = [int(r[0][len(prefix):]) for r in rows if r[0][len(prefix):].isdigit()]
        return f"{prefix}{(max(nums) + 1 if nums else 1):0{width}d}"

    # ---- drivers ----
    @property
    def drivers(self):
        return [Driver.from_dict(r) for r in self.conn.execute("SELECT * FROM drivers ORDER BY driver_id")]

    def find_driver(self, driver_id):
        row = self.conn.execute("SELECT * FROM drivers WHERE UPPER(driver_id)=UPPER(?)",
                                (str(driver_id).strip(),)).fetchone()
        return Driver.from_dict(row) if row else None

    def _write_driver(self, sql, params):
        try:
            with self.conn:
                self.conn.execute(sql, params)
        except sqlite3.IntegrityError:
            raise ValueError("That body number or plate number is already registered.")

    def add_driver(self, name, body_number, plate_number):
        if not name.strip() or not body_number.strip() or not plate_number.strip():
            raise ValueError("Name, body number and plate number are required.")
        d = Driver(self._next_id("drivers", "driver_id", "D", 3), name, body_number, plate_number)
        self._write_driver("INSERT INTO drivers VALUES (?,?,?,?)",
                           (d.driver_id, d.name, d.body_number, d.plate_number))
        return d

    def update_driver(self, driver_id, name, body_number, plate_number):
        if self.find_driver(driver_id) is None:
            raise KeyError(f"Driver '{driver_id}' not found.")
        if not name.strip() or not body_number.strip() or not plate_number.strip():
            raise ValueError("Name, body number and plate number are required.")
        d = Driver(driver_id, name, body_number, plate_number)
        self._write_driver("UPDATE drivers SET name=?, body_number=?, plate_number=? WHERE driver_id=?",
                           (d.name, d.body_number, d.plate_number, driver_id))
        return d

    # ---- trips ----
    def preview_fare(self, distance_km, passengers, trip_type, waiting_time=0):
        trip = make_trip(trip_type, trip_id="-", date="2000-01-01", driver_id="-", origin="-",
                         destination="-", distance_km=distance_km, passengers=passengers,
                         waiting_time=waiting_time)
        return trip.compute_fare(self.fare_matrix)

    def log_trip(self, driver_id, date, origin, destination, distance_km, passengers,
                 trip_type, waiting_time=0, trip_id=None):
        driver = self.find_driver(driver_id)
        if driver is None:
            raise KeyError("Choose a registered driver.")
        trip = make_trip(trip_type, trip_id=trip_id or self._next_id("trips", "trip_id", "T", 4),
                         date=date, driver_id=driver.driver_id, origin=origin, destination=destination,
                         distance_km=distance_km, passengers=passengers, waiting_time=waiting_time)
        trip.compute_fare(self.fare_matrix)
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO trips (trip_id,date,driver_id,origin,destination,distance_km,"
                "passengers,trip_type,waiting_time,fare) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (trip.trip_id, trip.date, trip.driver_id, trip.origin, trip.destination,
                 trip.distance_km, trip.passengers, trip.trip_type, trip.waiting_time, trip.fare))
        return trip

    @staticmethod
    def _row_to_trip(row):
        d = dict(row)
        return make_trip(d.pop("trip_type"), **d)

    def get_trip(self, trip_id):
        row = self.conn.execute("SELECT * FROM trips WHERE trip_id=?", (trip_id,)).fetchone()
        return self._row_to_trip(row) if row else None

    def update_trip(self, trip_id, **fields):
        if self.get_trip(trip_id) is None:
            raise KeyError(f"Trip '{trip_id}' not found.")
        return self.log_trip(trip_id=trip_id, **fields)

    def search_trips(self, date=None, driver_id=None, destination=None):
        sql, args = "SELECT * FROM trips WHERE 1=1", []
        if date:
            sql += " AND date=?"; args.append(date)
        if driver_id:
            sql += " AND driver_id=?"; args.append(driver_id)
        if destination:
            sql += " AND LOWER(destination) LIKE ?"; args.append(f"%{destination.strip().lower()}%")
        return [self._row_to_trip(r) for r in self.conn.execute(sql + " ORDER BY date, trip_id", args)]

    def delete_trip(self, trip_id):
        with self.conn:
            if self.conn.execute("DELETE FROM trips WHERE trip_id=?", (trip_id,)).rowcount == 0:
                raise KeyError(f"Trip '{trip_id}' not found.")

    def generate_report(self, date=None):
        where, args = ("WHERE date=?", [date]) if date else ("", [])
        per_day = self.conn.execute(f"SELECT date, COUNT(*) n, SUM(fare) total FROM trips {where} "
                                    "GROUP BY date ORDER BY date", args).fetchall()
        per_driver = self.conn.execute(
            "SELECT t.driver_id, COALESCE(d.name,'(removed)') name, COUNT(*) n, SUM(t.fare) total "
            "FROM trips t LEFT JOIN drivers d ON d.driver_id=t.driver_id "
            f"{where.replace('date', 't.date')} GROUP BY t.driver_id ORDER BY t.driver_id", args).fetchall()
        return {"per_day": per_day, "per_driver": per_driver,
                "total_trips": sum(r["n"] for r in per_day),
                "total_earnings": sum(r["total"] for r in per_day)}

    def edit_fare_matrix(self, name, value):
        self.fare_matrix.update_rate(name, value)
        with self.conn:
            self.conn.execute("UPDATE fare_matrix SET value=? WHERE name=?",
                              (self.fare_matrix.get_rate(name), name))


# =====================================================================
#  WEB PAGES  (plain HTML built with Python strings)
# =====================================================================
CSS = """
:root{--bg:#EEF3F3;--card:#fff;--ink:#12262A;--muted:#5B6F73;--line:#D3DEDE;--brand:#0E5A5A;--sun:#F2B705;--bad:#B3261E}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,"Segoe UI",Arial,sans-serif}
header{background:var(--brand);color:#fff}
.bar,nav,main{max-width:1040px;margin:auto;padding-left:16px;padding-right:16px}
.bar{padding-top:10px;display:flex;gap:12px;align-items:baseline;flex-wrap:wrap}
.bar h1{margin:0;font-size:28px}.bar span{opacity:.85;font-size:14px}
nav{display:flex;gap:2px;overflow-x:auto;padding-top:6px}
nav a{color:#fff;text-decoration:none;padding:9px 14px;border-radius:8px 8px 0 0;white-space:nowrap;opacity:.85}
nav a.on{background:var(--bg);color:var(--ink);opacity:1;border-bottom:3px solid var(--sun)}
main{padding-top:20px;padding-bottom:48px}
h2{margin:0 0 4px;font-size:26px}.sub{color:var(--muted);margin:0 0 16px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px;margin-bottom:18px;overflow-x:auto}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
label{display:block;font-size:14px;font-weight:600;margin-bottom:4px}
small{color:var(--muted)}
input,select{width:100%;padding:9px 10px;border:1px solid var(--line);border-radius:6px;font:inherit;background:var(--bg);color:var(--ink)}
button,.btn{display:inline-block;font:inherit;font-weight:600;padding:8px 16px;border-radius:6px;border:1px solid var(--brand);background:var(--brand);color:#fff;cursor:pointer;text-decoration:none}
.btn.ghost{background:transparent;color:var(--brand)}
button.warn{background:transparent;color:var(--bad);border-color:var(--bad)}
.sm{padding:3px 10px;font-size:14px}.row{display:flex;gap:10px;margin-top:14px;flex-wrap:wrap}
.meter{display:flex;justify-content:space-between;align-items:baseline;background:#12262A;color:var(--sun);border:4px solid var(--sun);border-radius:10px;padding:12px 20px;margin-top:16px}
.meter small{color:#C9D6D6}.meter b{font-size:46px;line-height:1;font-variant-numeric:tabular-nums}
table{width:100%;border-collapse:collapse;font-size:15px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);white-space:nowrap}
th{color:var(--muted)}.n{text-align:right!important}
.tag{padding:1px 8px;border-radius:99px;font-size:13px;border:1px solid var(--line)}.tag.s{background:var(--sun);border-color:var(--sun)}
.msg{padding:10px 14px;border-radius:8px;margin-bottom:14px;background:#DDF1EC;border:1px solid #A8D8CC}
.msg.error{background:#FBE3E1;border-color:#E9A9A4;color:var(--bad)}
.totals{display:flex;gap:28px;flex-wrap:wrap;margin-top:10px}.totals b{display:block;font-size:30px}
.empty{color:var(--muted)}.hide{display:none}form.inline{display:inline}
"""

LIVE_JS = """<script>
const f=document.querySelector('form[data-live]');
function sync(){
  const sp=f.elements.trip_type.value==='Special';
  f.querySelectorAll('.reg').forEach(e=>e.classList.toggle('hide',sp));
  f.querySelectorAll('.spe').forEach(e=>e.classList.toggle('hide',!sp));
  document.getElementById('mlabel').textContent=sp?'Special trip fare':'Regular trip fare';
  const q=new URLSearchParams({trip_type:f.elements.trip_type.value,distance_km:f.elements.distance_km.value,
    passengers:f.elements.passengers.value,waiting_time:f.elements.waiting_time.value});
  fetch('/api/fare?'+q).then(r=>r.json()).then(d=>{
    document.getElementById('meter').textContent='P'+Number(d.fare).toLocaleString('en-PH',{minimumFractionDigits:2,maximumFractionDigits:2})});
}
f.addEventListener('input',sync);sync();
</script>"""

NAV = [("drivers", "/drivers", "Drivers"), ("fare", "/fare", "Compute fare"),
       ("log", "/trips/new", "Log a trip"), ("trips", "/trips", "Trips"),
       ("reports", "/reports", "Reports"), ("matrix", "/matrix", "Fare matrix")]

RATE_FIELDS = [("base_fare", "Base fare (P)", "Per passenger, for the first base distance"),
               ("base_distance_km", "Base distance (km)", "Covered by the base fare"),
               ("per_km_rate", "Per-km rate (P)", "Regular trip, per extra km, per passenger"),
               ("special_rate", "Special trip rate (P per km)", "Exclusive ride")]


def e(x):
    return html.escape("" if x is None else str(x), quote=True)


def money(x):
    return f"P{float(x):,.2f}"


def layout(active, body, msg="", kind="", script=""):
    nav = "".join(f'<a href="{u}" class="{"on" if k == active else ""}">{t}</a>' for k, u, t in NAV)
    note = f'<div class="msg {e(kind)}">{e(msg)}</div>' if msg else ""
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>TriTrack</title>
<style>{CSS}</style></head><body>
<header><div class="bar"><h1>TriTrack</h1><span>Fares and trip records for TODA operators</span></div><nav>{nav}</nav></header>
<main>{note}{body}</main>{script}</body></html>"""


def trip_fields(t=None):
    t = t or {}
    sp = t.get("trip_type") == "Special"
    return f"""
<div><label for="trip_type">Trip type</label><select id="trip_type" name="trip_type">
 <option value="Regular" {"" if sp else "selected"}>Regular (shared)</option>
 <option value="Special" {"selected" if sp else ""}>Special (exclusive)</option></select></div>
<div><label for="distance_km">Distance (km)</label><input id="distance_km" name="distance_km" type="number" min="0.1" step="0.1" value="{e(t.get('distance_km', ''))}" required></div>
<div class="reg"><label for="passengers">Passengers</label><input id="passengers" name="passengers" type="number" min="1" step="1" value="{e(t.get('passengers') or 1)}"></div>
<div class="spe"><label for="waiting_time">Waiting time (minutes)</label><input id="waiting_time" name="waiting_time" type="number" min="0" step="1" value="{e(t.get('waiting_time') or 0)}"></div>"""


METER = '<div class="meter"><small id="mlabel">Fare</small><b id="meter">P0.00</b></div>'


def page_drivers(lg, query, form=None):
    editing = lg.find_driver(query["edit"]) if query.get("edit") else None
    v = form or (editing.to_dict() if editing else {})
    rows = "".join(
        f"<tr><td>{e(d.driver_id)}</td><td>{e(d.name)}</td><td>{e(d.body_number)}</td><td>{e(d.plate_number)}</td>"
        f'<td><a class="btn ghost sm" href="/drivers?edit={e(d.driver_id)}">Edit</a></td></tr>' for d in lg.drivers)
    table = (f"<table><tr><th>ID</th><th>Name</th><th>Body no.</th><th>Plate</th><th></th></tr>{rows}</table>"
             if rows else '<p class="empty">No drivers yet. Register the first driver above.</p>')
    label = f"Save changes to {e(editing.driver_id)}" if editing else "Register driver"
    cancel = '<a class="btn ghost" href="/drivers">Cancel</a>' if editing else ""
    return f"""<h2>Drivers</h2><p class="sub">Register tricycle drivers and keep their body and plate numbers up to date.</p>
<div class="panel"><form method="post" action="/drivers">
<input type="hidden" name="driver_id" value="{e(editing.driver_id if editing else v.get('driver_id', ''))}">
<div class="grid">
<div><label for="name">Driver name</label><input id="name" name="name" value="{e(v.get('name', ''))}" required></div>
<div><label for="body_number">Body number</label><input id="body_number" name="body_number" value="{e(v.get('body_number', ''))}" required></div>
<div><label for="plate_number">Plate number</label><input id="plate_number" name="plate_number" value="{e(v.get('plate_number', ''))}" required></div></div>
<div class="row"><button>{label}</button>{cancel}</div></form></div>
<div class="panel">{table}</div>"""


def page_fare():
    return f"""<h2>Compute fare</h2><p class="sub">Check a fare from the fare matrix. Nothing is saved.</p>
<div class="panel"><form data-live onsubmit="return false"><div class="grid">{trip_fields()}</div>{METER}</form></div>"""


def page_trip_form(lg, trip_id=None, values=None):
    t = values
    if t is None and trip_id:
        trip = lg.get_trip(trip_id)
        t = trip.to_dict() if trip else None
    drivers = lg.drivers
    if not drivers:
        return '<div class="panel empty">Register a driver first, then you can log trips. <a href="/drivers">Go to Drivers</a></div>'
    t = t or {}
    opts = "".join(f'<option value="{e(d.driver_id)}" {"selected" if t.get("driver_id") == d.driver_id else ""}>'
                   f"{e(d.driver_id)} - {e(d.name)}</option>" for d in drivers)
    action = f"/trips/{e(trip_id)}/edit" if trip_id else "/trips/new"
    cancel = '<a class="btn ghost" href="/trips">Cancel</a>' if trip_id else ""
    return f"""<h2>{"Edit trip " + e(trip_id) if trip_id else "Log a trip"}</h2>
<p class="sub">The fare is computed automatically and saved with the trip.</p>
<div class="panel"><form method="post" action="{action}" data-live><div class="grid">
<div><label for="driver_id">Driver</label><select id="driver_id" name="driver_id" required><option value="">Choose driver</option>{opts}</select></div>
<div><label for="date">Date</label><input id="date" name="date" type="date" value="{e(t.get('date') or date.today().isoformat())}" required></div>
<div><label for="origin">Origin</label><input id="origin" name="origin" value="{e(t.get('origin', ''))}" required></div>
<div><label for="destination">Destination</label><input id="destination" name="destination" value="{e(t.get('destination', ''))}" required></div>
{trip_fields(t)}</div>{METER}
<div class="row"><button>{"Save changes" if trip_id else "Save trip"}</button>{cancel}</div></form></div>"""


def page_trips(lg, q):
    rows = lg.search_trips(q["date"], q["driver"], q["dest"])
    opts = "".join(f'<option value="{e(d.driver_id)}" {"selected" if q["driver"] == d.driver_id else ""}>'
                   f"{e(d.driver_id)} - {e(d.name)}</option>" for d in lg.drivers)
    body = ""
    for t in rows:
        tag = "s" if t.trip_type == "Special" else ""
        body += (f"<tr><td>{e(t.trip_id)}</td><td>{e(t.date)}</td><td>{e(t.driver_id)}</td>"
                 f"<td>{e(t.origin)} to {e(t.destination)}</td><td class=\"n\">{t.distance_km:g}</td>"
                 f"<td class=\"n\">{'-' if t.trip_type == 'Special' else t.passengers}</td>"
                 f'<td><span class="tag {tag}">{t.trip_type}</span></td><td class="n">{money(t.fare)}</td>'
                 f'<td><a class="btn ghost sm" href="/trips/{e(t.trip_id)}/edit">Edit</a> '
                 f'<form class="inline" method="post" action="/trips/{e(t.trip_id)}/delete" '
                 f"onsubmit=\"return confirm('Delete {e(t.trip_id)}?')\"><button class=\"warn sm\">Delete</button></form></td></tr>")
    if rows:
        table = ("<table><tr><th>ID</th><th>Date</th><th>Driver</th><th>Route</th><th class=\"n\">km</th>"
                 "<th class=\"n\">Pax</th><th>Type</th><th class=\"n\">Fare</th><th></th></tr>" + body + "</table>"
                 f'<div class="totals"><div><small>Trips shown</small><b>{len(rows)}</b></div>'
                 f'<div><small>Total fares</small><b>{money(sum(t.fare for t in rows))}</b></div></div>')
    else:
        table = '<p class="empty">No trips match. Log a trip or clear the filters.</p>'
    return f"""<h2>Trips</h2><p class="sub">Search by date, driver or destination. Edit a trip to correct it, or delete it.</p>
<div class="panel"><form method="get" action="/trips"><div class="grid">
<div><label for="date">Date</label><input id="date" name="date" type="date" value="{e(q['date'])}"></div>
<div><label for="driver">Driver</label><select id="driver" name="driver"><option value="">All drivers</option>{opts}</select></div>
<div><label for="dest">Destination contains</label><input id="dest" name="dest" value="{e(q['dest'])}"></div></div>
<div class="row"><button>Search</button><a class="btn ghost" href="/trips">Clear</a></div></form></div>
<div class="panel">{table}</div>"""


def page_reports(lg, d):
    r = lg.generate_report(d or None)
    if r["total_trips"]:
        days = "".join(f'<tr><td>{e(x["date"])}</td><td class="n">{x["n"]}</td><td class="n">{money(x["total"])}</td></tr>' for x in r["per_day"])
        drvs = "".join(f'<tr><td>{e(x["driver_id"])}</td><td>{e(x["name"])}</td><td class="n">{x["n"]}</td><td class="n">{money(x["total"])}</td></tr>' for x in r["per_driver"])
        detail = (f'<div class="panel"><h3>Daily summary</h3><table><tr><th>Date</th><th class="n">Trips</th><th class="n">Earnings</th></tr>{days}</table></div>'
                  f'<div class="panel"><h3>Per-driver summary</h3><table><tr><th>ID</th><th>Name</th><th class="n">Trips</th><th class="n">Earnings</th></tr>{drvs}</table></div>')
    else:
        detail = '<div class="panel empty">No trips recorded for this selection.</div>'
    return f"""<h2>Reports</h2><p class="sub">Total trips and earnings per day and per driver.</p>
<div class="panel"><form method="get" action="/reports"><div class="grid"><div><label for="date">Date (leave blank for all)</label>
<input id="date" name="date" type="date" value="{e(d)}"></div></div><div class="row"><button>Show report</button></div></form></div>
<div class="panel"><div class="totals"><div><small>Total trips</small><b>{r['total_trips']}</b></div>
<div><small>Total earnings</small><b>{money(r['total_earnings'])}</b></div></div></div>{detail}"""


def page_matrix(lg):
    fields = "".join(f'<div><label for="{n}">{l}</label><input id="{n}" name="{n}" type="number" min="0" step="0.5" '
                     f'value="{lg.fare_matrix.get_rate(n):g}" required><small>{h}</small></div>' for n, l, h in RATE_FIELDS)
    return f"""<h2>Fare matrix</h2><p class="sub">Sample rates used for every fare. Changes apply to trips logged or edited from now on.</p>
<div class="panel"><form method="post" action="/matrix"><div class="grid">{fields}</div>
<div class="row"><button>Save fare matrix</button></div></form></div>
<div class="panel"><p style="margin:0">Regular fare = (base fare + extra km x per-km rate) x passengers.
Special fare = km x special rate (at least the base fare) + P1 per waiting minute.</p></div>"""


# =====================================================================
#  WEB SERVER  (built-in http.server)
# =====================================================================
def trip_args(f):
    special = f.get("trip_type") == "Special"
    return dict(trip_type=f.get("trip_type", "Regular"), distance_km=f.get("distance_km", ""),
                passengers=1 if special else f.get("passengers", "1"),
                waiting_time=f.get("waiting_time", "0") if special else 0)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # keep the terminal quiet

    # ---- response helpers ----
    def send(self, body, status=200, ctype="text/html; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, path, msg="", kind=""):
        if msg:
            sep = "&" if "?" in path else "?"
            path += f"{sep}msg={quote_plus(msg)}&kind={kind}"
        self.send_response(303)
        self.send_header("Location", path)
        self.end_headers()

    # ---- routing ----
    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def route(self, method):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        form = {}
        if method == "POST":
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8")
            form = {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}
        lg = TripLogger()
        try:
            self.dispatch(method, url.path.rstrip("/") or "/", query, form, lg)
        except Exception as err:  # never crash the server on one bad request
            self.send(layout("", f'<div class="msg error">Something went wrong: {e(err)}</div>'), 500)
        finally:
            lg.close()

    def dispatch(self, method, path, query, form, lg):
        msg, kind = query.get("msg", ""), query.get("kind", "")
        page = lambda active, body, script="": self.send(layout(active, body, msg, kind, script))

        if path == "/":
            return self.redirect("/trips")

        if path == "/drivers":
            if method == "POST":
                try:
                    if form.get("driver_id"):
                        lg.update_driver(form["driver_id"], form.get("name", ""), form.get("body_number", ""), form.get("plate_number", ""))
                        return self.redirect("/drivers", "Driver updated.", "ok")
                    d = lg.add_driver(form.get("name", ""), form.get("body_number", ""), form.get("plate_number", ""))
                    return self.redirect("/drivers", f"Registered {d.driver_id}.", "ok")
                except (ValueError, KeyError) as err:
                    return self.send(layout("drivers", page_drivers(lg, {}, form), err.args[0], "error"))
            return page("drivers", page_drivers(lg, query))

        if path == "/fare":
            return page("fare", page_fare(), LIVE_JS)

        if path == "/api/fare":
            try:
                a = trip_args(query)
                fare = lg.preview_fare(a["distance_km"], a["passengers"], a["trip_type"], a["waiting_time"])
            except (ValueError, KeyError):
                fare = 0
            return self.send(json.dumps({"fare": fare}), ctype="application/json")

        m = re.fullmatch(r"/trips/(new|[A-Za-z0-9]+/edit)", path)
        if m:
            trip_id = None if m.group(1) == "new" else m.group(1).split("/")[0]
            if trip_id and lg.get_trip(trip_id) is None:
                return self.redirect("/trips", "Trip not found.", "error")
            if method == "POST":
                try:
                    lg.log_trip(form.get("driver_id", ""), form.get("date", ""), form.get("origin", ""),
                                form.get("destination", ""), trip_id=trip_id, **trip_args(form))
                    return self.redirect("/trips", "Trip updated." if trip_id else "Trip saved.", "ok")
                except (ValueError, KeyError) as err:
                    return self.send(layout("log", page_trip_form(lg, trip_id, form), err.args[0], "error", LIVE_JS))
            return page("log", page_trip_form(lg, trip_id), LIVE_JS if lg.drivers else "")

        m = re.fullmatch(r"/trips/([A-Za-z0-9]+)/delete", path)
        if m and method == "POST":
            try:
                lg.delete_trip(m.group(1))
                return self.redirect("/trips", f"Deleted {m.group(1)}.", "ok")
            except KeyError as err:
                return self.redirect("/trips", err.args[0], "error")

        if path == "/trips":
            q = {k: query.get(k, "").strip() for k in ("date", "driver", "dest")}
            return page("trips", page_trips(lg, q))

        if path == "/reports":
            return page("reports", page_reports(lg, query.get("date", "").strip()))

        if path == "/matrix":
            if method == "POST":
                try:
                    for name, _, _ in RATE_FIELDS:
                        lg.edit_fare_matrix(name, form.get(name, ""))
                    return self.redirect("/matrix", "Fare matrix saved.", "ok")
                except (ValueError, KeyError) as err:
                    return self.redirect("/matrix", str(err.args[0]), "error")
            return page("matrix", page_matrix(lg))

        self.send(layout("", '<div class="msg error">Page not found.</div>'), 404)


def main():
    TripLogger().close()  # creates tritrack.db and the tables on first run
    try:
        server = HTTPServer((HOST, PORT), Handler)
    except OSError:
        print(f"Port {PORT} is already in use. Close the other TriTrack window, or change PORT at the top of this file.")
        return
    url = f"http://{HOST}:{PORT}"
    print(f"TriTrack is running at {url}\nPress Ctrl+C to stop.")
    try:
        webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped. Your records are saved in tritrack.db.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
