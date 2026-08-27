"""
SQLite database setup for the Solar Dashboard backend.
Uses a single file DB (solar.db) - simple and sufficient for 2 users / a home Synology box.
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data" / "solar.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def init_db():
    with get_conn() as conn:
        conn.executescript(
            """
            -- One row per collector poll of the whole system.
            CREATE TABLE IF NOT EXISTS system_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,                 -- ISO8601 UTC timestamp
                current_watts REAL,                -- instantaneous production, watts
                lifetime_kwh REAL,                 -- cumulative energy counter from PVS (production meter)
                consumption_current_watts REAL,    -- instantaneous NET grid power, watts.
                                                    -- Positive = importing from grid, negative = exporting to grid.
                consumption_lifetime_kwh REAL      -- cumulative NET (export - import), can trend either sign
            );
            CREATE INDEX IF NOT EXISTS idx_system_readings_ts ON system_readings(ts);

            -- One row per panel (microinverter) per poll.
            CREATE TABLE IF NOT EXISTS panel_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                serial TEXT NOT NULL,
                panel_label TEXT,                  -- friendly name/position, editable later
                current_watts REAL,
                lifetime_kwh REAL,
                temperature_c REAL,
                voltage REAL
            );
            CREATE INDEX IF NOT EXISTS idx_panel_readings_ts ON panel_readings(ts);
            CREATE INDEX IF NOT EXISTS idx_panel_readings_serial ON panel_readings(serial);

            -- PG&E usage imported from Green Button CSV export (manual, self-access download).
            CREATE TABLE IF NOT EXISTS pge_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usage_date TEXT NOT NULL UNIQUE,   -- YYYY-MM-DD
                kwh_used REAL,                     -- energy drawn from grid that day
                kwh_generated REAL,                -- if PG&E's export also includes NEM export/generation
                cost_dollars REAL,
                imported_at TEXT NOT NULL
            );

            -- Optional friendly names for panels (e.g. "Roof - SW corner, row 2").
            CREATE TABLE IF NOT EXISTS panel_labels (
                serial TEXT PRIMARY KEY,
                label TEXT
            );
            """
        )
        _migrate_add_grid_columns(conn)


def _migrate_add_grid_columns(conn):
    """
    Adds grid_export_lifetime_kwh / grid_import_lifetime_kwh to an
    already-existing system_readings table (safe to run every startup - a
    no-op once the columns exist). These are separate always-increasing
    counters from the PVS6's consumption meter (negLtea3phsumKwh /
    posLtea3phsumKwh), which is what lets us compute "kWh sent to the grid"
    for any period the same way we do for production.
    """
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(system_readings)")}
    if "grid_export_lifetime_kwh" not in existing:
        conn.execute("ALTER TABLE system_readings ADD COLUMN grid_export_lifetime_kwh REAL")
    if "grid_import_lifetime_kwh" not in existing:
        conn.execute("ALTER TABLE system_readings ADD COLUMN grid_import_lifetime_kwh REAL")


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
