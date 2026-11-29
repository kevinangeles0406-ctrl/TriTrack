"""trip_logger.py - TripLogger: all driver/trip/report logic, stored in SQLite."""
import sqlite3

from database import DB_PATH, connect, init_db
from fare_matrix import FareMatrix
from models import Driver, make_trip


class TripLogger:
    def __init__(self, path=DB_PATH):
        init_db(path)
        self.conn = connect(path)
        self.fare_matrix = FareMatrix()
        self.fare_matrix.load_matrix(
            {r["name"]: r["value"] for r in self.conn.execute("SELECT * FROM fare_matrix")})

    def close(self):
        self.conn.close()

    # ---------- helpers ----------
    def _next_id(self, table, column, prefix, width):
        rows = self.conn.execute(f"SELECT {column} FROM {table}").fetchall()
        nums = [int(r[0][len(prefix):]) for r in rows if r[0][len(prefix):].isdigit()]
        return f"{prefix}{(max(nums) + 1 if nums else 1):0{width}d}"

    @staticmethod
    def _row_to_trip(row):
        d = dict(row)
        return make_trip(d.pop("trip_type"), **d)

    # ---------- drivers ----------
    @property
    def drivers(self):
        rows = self.conn.execute("SELECT * FROM drivers ORDER BY driver_id").fetchall()
        return [Driver.from_dict(r) for r in rows]

    def find_driver(self, driver_id):
        row = self.conn.execute("SELECT * FROM drivers WHERE UPPER(driver_id)=UPPER(?)",
                                (driver_id.strip(),)).fetchone()
        return Driver.from_dict(row) if row else None

    def _save_driver(self, sql, params):
        try:
            with self.conn:
                self.conn.execute(sql, params)
        except sqlite3.IntegrityError:
            raise ValueError("That body number or plate number is already registered.")

    def add_driver(self, name, body_number, plate_number):
        if not name.strip() or not body_number.strip() or not plate_number.strip():
            raise ValueError("Name, body number and plate number are required.")
        d = Driver(self._next_id("drivers", "driver_id", "D", 3), name, body_number, plate_number)
        self._save_driver("INSERT INTO drivers VALUES (?,?,?,?)",
                          (d.driver_id, d.name, d.body_number, d.plate_number))
        return d

    def update_driver(self, driver_id, name, body_number, plate_number):
        if self.find_driver(driver_id) is None:
            raise KeyError(f"Driver '{driver_id}' not found.")
        if not name.strip() or not body_number.strip() or not plate_number.strip():
            raise ValueError("Name, body number and plate number are required.")
        d = Driver(driver_id, name, body_number, plate_number)
        self._save_driver("UPDATE drivers SET name=?, body_number=?, plate_number=? WHERE driver_id=?",
                          (d.name, d.body_number, d.plate_number, driver_id))
        return d

    # ---------- trips ----------
    def preview_fare(self, distance_km, passengers, trip_type, waiting_time=0):
        trip = make_trip(trip_type, trip_id="-", date="2000-01-01", driver_id="-",
                         origin="-", destination="-", distance_km=distance_km,
                         passengers=passengers, waiting_time=waiting_time)
        return trip.compute_fare(self.fare_matrix)

    def _save_trip(self, trip, replace):
        verb = "INSERT OR REPLACE" if replace else "INSERT"
        with self.conn:
            self.conn.execute(
                f"{verb} INTO trips (trip_id,date,driver_id,origin,destination,distance_km,"
                "passengers,trip_type,waiting_time,fare) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (trip.trip_id, trip.date, trip.driver_id, trip.origin, trip.destination,
                 trip.distance_km, trip.passengers, trip.trip_type, trip.waiting_time, trip.fare))

    def log_trip(self, driver_id, date, origin, destination, distance_km,
                 passengers, trip_type, waiting_time=0, trip_id=None):
        driver = self.find_driver(driver_id)
        if driver is None:
            raise KeyError("Choose a registered driver.")
        replace = trip_id is not None
        trip = make_trip(trip_type, trip_id=trip_id or self._next_id("trips", "trip_id", "T", 4),
                         date=date, driver_id=driver.driver_id, origin=origin,
                         destination=destination, distance_km=distance_km,
                         passengers=passengers, waiting_time=waiting_time)
        trip.compute_fare(self.fare_matrix)
        self._save_trip(trip, replace)
        return trip

    def get_trip(self, trip_id):
        row = self.conn.execute("SELECT * FROM trips WHERE trip_id=?", (trip_id,)).fetchone()
        return self._row_to_trip(row) if row else None

    def update_trip(self, trip_id, **fields):
        """Correct a trip; the fare is recomputed from the current fare matrix."""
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
        rows = self.conn.execute(sql + " ORDER BY date, trip_id", args).fetchall()
        return [self._row_to_trip(r) for r in rows]

    def delete_trip(self, trip_id):
        with self.conn:
            if self.conn.execute("DELETE FROM trips WHERE trip_id=?", (trip_id,)).rowcount == 0:
                raise KeyError(f"Trip '{trip_id}' not found.")

    # ---------- reports ----------
    def generate_report(self, date=None):
        where, args = ("WHERE date=?", [date]) if date else ("", [])
        q = self.conn.execute
        per_day = q(f"SELECT date, COUNT(*) n, SUM(fare) total FROM trips {where} "
                    "GROUP BY date ORDER BY date", args).fetchall()
        per_driver = q(f"SELECT t.driver_id, COALESCE(d.name,'(removed)') name, COUNT(*) n, "
                       f"SUM(t.fare) total FROM trips t LEFT JOIN drivers d "
                       f"ON d.driver_id=t.driver_id {where.replace('date', 't.date')} "
                       "GROUP BY t.driver_id ORDER BY t.driver_id", args).fetchall()
        return {"per_day": per_day, "per_driver": per_driver,
                "total_trips": sum(r["n"] for r in per_day),
                "total_earnings": sum(r["total"] for r in per_day)}

    # ---------- fare matrix ----------
    def edit_fare_matrix(self, name, value):
        self.fare_matrix.update_rate(name, value)
        with self.conn:
            self.conn.execute("UPDATE fare_matrix SET value=? WHERE name=?",
                              (self.fare_matrix.get_rate(name), name))
