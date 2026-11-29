"""database.py - SQLite database setup (file: tritrack.db, created automatically)."""
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tritrack.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS drivers (
    driver_id    TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    body_number  TEXT NOT NULL UNIQUE,
    plate_number TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS trips (
    trip_id      TEXT PRIMARY KEY,
    date         TEXT NOT NULL,
    driver_id    TEXT NOT NULL REFERENCES drivers(driver_id),
    origin       TEXT NOT NULL,
    destination  TEXT NOT NULL,
    distance_km  REAL NOT NULL CHECK (distance_km > 0),
    passengers   INTEGER NOT NULL CHECK (passengers >= 1),
    trip_type    TEXT NOT NULL CHECK (trip_type IN ('Regular', 'Special')),
    waiting_time REAL NOT NULL DEFAULT 0,
    fare         REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS fare_matrix (
    name  TEXT PRIMARY KEY,
    value REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trips_date ON trips(date);
CREATE INDEX IF NOT EXISTS idx_trips_driver ON trips(driver_id);
"""


def connect(path=DB_PATH):
    """Open a connection (rows behave like dicts, foreign keys enforced)."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path=DB_PATH):
    """Create tables and insert the sample fare rates the first time."""
    from fare_matrix import DEFAULT_MATRIX
    with connect(path) as conn:
        conn.executescript(SCHEMA)
        for name, value in DEFAULT_MATRIX.items():
            conn.execute("INSERT OR IGNORE INTO fare_matrix(name, value) VALUES (?, ?)",
                         (name, value))
