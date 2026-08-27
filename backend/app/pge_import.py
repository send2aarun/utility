"""
Import PG&E "Green Button - Download My Data" CSV exports.

How to get the file (no third-party registration needed - PG&E calls this
"Self-Access User"):
  1. Log in at pge.com
  2. Energy Usage Details -> Green Button -> Download My Data
  3. Choose a date range (PG&E lets you export up to ~3 years at once) and
     download the CSV.
  4. Drop the CSV in backend/data/incoming/ (create that folder) and call
     POST /pge/import with the filename, or just run this file directly:
         python -m app.pge_import my_export.csv

PG&E's CSV format has changed over the years and differs for NEM (solar)
customers vs standard. This parser is intentionally forgiving: it looks for
columns that look like a date, a usage kWh value, and a cost value, rather
than hard-coding exact column names. If your file doesn't parse, open it in
a spreadsheet, check the header row, and adjust COLUMN_HINTS below.
"""
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

from .database import get_conn

COLUMN_HINTS = {
    "date": ["date", "usage date", "start date"],
    "kwh": ["usage (kwh)", "usage", "consumption", "kwh"],
    "cost": ["cost", "cost ($)", "charge"],
}


def _find_column(header: list[str], hints: list[str]) -> int | None:
    lowered = [h.strip().lower() for h in header]
    for hint in hints:
        for i, col in enumerate(lowered):
            if hint in col:
                return i
    return None


def import_csv(path: str) -> dict:
    """
    Duplicate/overlap handling: rows are first aggregated per-date *within
    this file* (so a CSV with multiple sub-daily rows for the same date
    still sums into one correct daily total), then written to the database
    with REPLACE semantics - each date's stored value is fully replaced by
    what this import computed for it, never added on top of what was already
    there. That makes re-uploading the same file, or uploading CSVs with
    overlapping date ranges (e.g. sequential chunks of a multi-year
    historical backfill), safe to do any number of times: the result always
    converges to the same correct numbers instead of silently doubling.
    """
    p = Path(path)
    rows_skipped = 0

    with open(p, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        rows = list(reader)

    # PG&E exports usually have a few metadata lines before the real header.
    # Find the first row that looks like a header (contains "date" and "usage"/"cost").
    header_idx = None
    for i, row in enumerate(rows):
        joined = ",".join(row).lower()
        if "date" in joined and ("usage" in joined or "kwh" in joined):
            header_idx = i
            break
    if header_idx is None:
        raise ValueError("Could not find a header row in this CSV. Open it and check the format.")

    header = rows[header_idx]
    date_col = _find_column(header, COLUMN_HINTS["date"])
    kwh_col = _find_column(header, COLUMN_HINTS["kwh"])
    cost_col = _find_column(header, COLUMN_HINTS["cost"])

    if date_col is None or kwh_col is None:
        raise ValueError(f"Couldn't identify date/kwh columns in header: {header}")

    # Pass 1: aggregate every row in *this file* by date, in memory.
    daily: dict[str, dict] = {}
    for row in rows[header_idx + 1:]:
        if len(row) <= max(date_col, kwh_col):
            rows_skipped += 1
            continue
        raw_date = row[date_col].strip()
        raw_kwh = row[kwh_col].strip()
        if not raw_date or not raw_kwh:
            rows_skipped += 1
            continue
        usage_date = _parse_date(raw_date)
        if usage_date is None:
            rows_skipped += 1
            continue
        try:
            kwh = float(raw_kwh)
        except ValueError:
            rows_skipped += 1
            continue
        cost = None
        if cost_col is not None and len(row) > cost_col:
            try:
                cost = float(row[cost_col].replace("$", "").strip())
            except ValueError:
                cost = None

        entry = daily.setdefault(usage_date, {"kwh": 0.0, "cost": None})
        entry["kwh"] += kwh
        if cost is not None:
            entry["cost"] = (entry["cost"] or 0.0) + cost

    # Pass 2: replace (not add-onto) each date's stored row.
    with get_conn() as conn:
        for usage_date, entry in daily.items():
            conn.execute(
                """INSERT INTO pge_usage (usage_date, kwh_used, cost_dollars, imported_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(usage_date) DO UPDATE SET
                        kwh_used = excluded.kwh_used,
                        cost_dollars = excluded.cost_dollars,
                        imported_at = excluded.imported_at""",
                (usage_date, entry["kwh"], entry["cost"], datetime.now(timezone.utc).isoformat()),
            )

    return {"rows_imported": len(daily), "rows_skipped": rows_skipped}


def _parse_date(raw: str) -> str | None:
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python -m app.pge_import <path-to-csv>")
        sys.exit(1)
    from .database import init_db
    init_db()
    result = import_csv(sys.argv[1])
    print(result)
