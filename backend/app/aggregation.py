"""
Aggregation logic.

Key idea: the PVS reports a *cumulative lifetime energy counter* (kWh) per
inverter/panel and for the whole system, in addition to instantaneous watts.
That counter only ever goes up. So "production today" = (latest lifetime_kwh)
- (lifetime_kwh at the most recent reading before today's midnight).
Same pattern for week / month / year / since-install. This is far more
accurate than summing instantaneous watt samples, and it self-corrects for
any gaps in polling (Pi reboot, wifi drop, etc).
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .database import get_conn

# Change if you're not in California.
LOCAL_TZ = ZoneInfo("America/Los_Angeles")


def _period_start_utc(period: str, now_local: datetime) -> datetime:
    if period == "today":
        start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "week":
        start = (now_local - timedelta(days=now_local.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    elif period == "month":
        start = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif period == "year":
        start = now_local.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        raise ValueError(period)
    return start.astimezone(timezone.utc)


def _kwh_produced_since(
    conn, since_utc_iso: str | None, table: str, serial: str | None = None, column: str = "lifetime_kwh"
) -> float | None:
    """
    Returns <column>(now) - <column>(closest reading at/after since_utc_iso).
    If since_utc_iso is None ("since install" / lifetime), returns the raw
    current value of <column> instead of diffing - the PVS6 hardware already
    tracks this as a true cumulative counter since commissioning, so no diff
    is needed (or correct - our own DB doesn't go back that far). `column`
    must be a trusted, hardcoded string (never user input) since it's
    interpolated into the SQL.
    """
    where_serial = "AND serial = ?" if serial else ""
    params_latest = (serial,) if serial else ()

    latest = conn.execute(
        f"SELECT {column} as v FROM {table} WHERE {column} IS NOT NULL {where_serial} ORDER BY ts DESC LIMIT 1",
        params_latest,
    ).fetchone()
    if latest is None:
        return None

    if since_utc_iso is None:
        # "Since install" / lifetime: `column` is already a cumulative counter
        # tracked by the PVS6 hardware itself since it was commissioned -
        # years of real history we never polled. Report it directly instead
        # of diffing from our own first-ever database row, which would only
        # reflect "since this dashboard started polling" (a few days of data)
        # rather than the panel/system's true lifetime production.
        return round(latest["v"], 3)
    else:
        params_baseline = (since_utc_iso,) + ((serial,) if serial else ())
        baseline = conn.execute(
            f"""SELECT {column} as v FROM {table}
                WHERE {column} IS NOT NULL AND ts >= ? {where_serial}
                ORDER BY ts ASC LIMIT 1""",
            params_baseline,
        ).fetchone()
        if baseline is None:
            # No reading yet in this period (e.g. right after midnight) -> use latest as baseline -> 0
            baseline = latest

    if baseline is None:
        return None
    return round(max(latest["v"] - baseline["v"], 0), 3)


def get_summary() -> dict:
    now_local = datetime.now(LOCAL_TZ)
    with get_conn() as conn:
        latest_row = conn.execute(
            "SELECT * FROM system_readings ORDER BY ts DESC LIMIT 1"
        ).fetchone()

        result = {
            "current_watts": latest_row["current_watts"] if latest_row else None,
            "last_updated": latest_row["ts"] if latest_row else None,
            "today_kwh": _kwh_produced_since(conn, _period_start_utc("today", now_local).isoformat(), "system_readings"),
            "week_kwh": _kwh_produced_since(conn, _period_start_utc("week", now_local).isoformat(), "system_readings"),
            "month_kwh": _kwh_produced_since(conn, _period_start_utc("month", now_local).isoformat(), "system_readings"),
            "year_kwh": _kwh_produced_since(conn, _period_start_utc("year", now_local).isoformat(), "system_readings"),
            "lifetime_kwh": _kwh_produced_since(conn, None, "system_readings"),
        }
    return result


def get_grid_summary() -> dict:
    """
    Live grid import/export, straight from the PVS6's own consumption meter -
    no PG&E account or API involved. consumption_current_watts is NET grid
    power: positive = importing from the grid, negative = exporting to it.
    grid_export_lifetime_kwh / grid_import_lifetime_kwh are separate
    always-increasing counters (like an odometer), so we can diff them for
    "kWh sent to the grid" over any period, same as production.
    """
    now_local = datetime.now(LOCAL_TZ)
    with get_conn() as conn:
        latest_row = conn.execute(
            "SELECT * FROM system_readings ORDER BY ts DESC LIMIT 1"
        ).fetchone()

        net_watts = latest_row["consumption_current_watts"] if latest_row else None
        exporting_now_watts = -net_watts if (net_watts is not None and net_watts < 0) else 0
        importing_now_watts = net_watts if (net_watts is not None and net_watts >= 0) else 0

        def export_kwh(since_iso):
            return _kwh_produced_since(conn, since_iso, "system_readings", column="grid_export_lifetime_kwh")

        def import_kwh(since_iso):
            return _kwh_produced_since(conn, since_iso, "system_readings", column="grid_import_lifetime_kwh")

        result = {
            "last_updated": latest_row["ts"] if latest_row else None,
            "exporting_now_watts": exporting_now_watts,
            "importing_now_watts": importing_now_watts,
            "exported_today_kwh": export_kwh(_period_start_utc("today", now_local).isoformat()),
            "exported_week_kwh": export_kwh(_period_start_utc("week", now_local).isoformat()),
            "exported_month_kwh": export_kwh(_period_start_utc("month", now_local).isoformat()),
            "exported_year_kwh": export_kwh(_period_start_utc("year", now_local).isoformat()),
            "exported_lifetime_kwh": export_kwh(None),
            "imported_today_kwh": import_kwh(_period_start_utc("today", now_local).isoformat()),
            "imported_week_kwh": import_kwh(_period_start_utc("week", now_local).isoformat()),
            "imported_month_kwh": import_kwh(_period_start_utc("month", now_local).isoformat()),
            "imported_year_kwh": import_kwh(_period_start_utc("year", now_local).isoformat()),
            "imported_lifetime_kwh": import_kwh(None),
        }
    return result


def get_panel_summary() -> list[dict]:
    now_local = datetime.now(LOCAL_TZ)
    with get_conn() as conn:
        serials = [r["serial"] for r in conn.execute(
            "SELECT DISTINCT serial FROM panel_readings"
        ).fetchall()]

        labels = {r["serial"]: r["label"] for r in conn.execute("SELECT * FROM panel_labels").fetchall()}

        panels = []
        for serial in serials:
            latest = conn.execute(
                "SELECT * FROM panel_readings WHERE serial = ? ORDER BY ts DESC LIMIT 1",
                (serial,),
            ).fetchone()
            panels.append({
                "serial": serial,
                "label": labels.get(serial, serial),
                "current_watts": latest["current_watts"] if latest else None,
                "last_updated": latest["ts"] if latest else None,
                "today_kwh": _kwh_produced_since(conn, _period_start_utc("today", now_local).isoformat(), "panel_readings", serial),
                "week_kwh": _kwh_produced_since(conn, _period_start_utc("week", now_local).isoformat(), "panel_readings", serial),
                "month_kwh": _kwh_produced_since(conn, _period_start_utc("month", now_local).isoformat(), "panel_readings", serial),
                "year_kwh": _kwh_produced_since(conn, _period_start_utc("year", now_local).isoformat(), "panel_readings", serial),
                "lifetime_kwh": _kwh_produced_since(conn, None, "panel_readings", serial),
            })
        # Sort weakest-producing-today first so underperforming panels are easy to spot.
        panels.sort(key=lambda p: (p["today_kwh"] is None, p["today_kwh"] or 0))
        return panels


def _bucketed_kwh(conn, table: str, column: str, boundaries_utc_iso: list[str]) -> list[float | None]:
    """
    boundaries_utc_iso defines N buckets from N+1 boundary timestamps.
    Returns N deltas of `column` between consecutive boundaries - same
    diff-a-cumulative-counter idea as _kwh_produced_since, just repeated
    bucket by bucket to build a timeline instead of one single total.
    """
    values = []
    for b in boundaries_utc_iso:
        row = conn.execute(
            f"SELECT {column} as v FROM {table} WHERE {column} IS NOT NULL AND ts >= ? ORDER BY ts ASC LIMIT 1",
            (b,),
        ).fetchone()
        if row is None:
            # No reading at/after this boundary yet (e.g. the current, still-in-progress
            # bucket) - fall back to the latest reading we do have.
            row = conn.execute(
                f"SELECT {column} as v FROM {table} WHERE {column} IS NOT NULL ORDER BY ts DESC LIMIT 1"
            ).fetchone()
        values.append(row["v"] if row else None)

    deltas = []
    for i in range(len(values) - 1):
        if values[i] is None or values[i + 1] is None:
            deltas.append(None)
        else:
            deltas.append(round(max(values[i + 1] - values[i], 0), 3))
    return deltas


def get_history(period: str = "today") -> dict:
    """
    Timeline for the history chart: hourly buckets for "today", daily buckets
    for "week"/"month". For each bucket, returns how much was produced and
    how much was sent to the grid - "used at home" is produced minus
    exported, computed in the UI layer so this stays a simple, reusable
    shape (same pattern as get_summary/get_grid_summary, just bucketed).
    """
    now_local = datetime.now(LOCAL_TZ)

    if period == "today":
        day_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        n = now_local.hour + 1
        boundaries_local = [day_start + timedelta(hours=h) for h in range(n + 1)]
        labels = [b.strftime("%-I%p").lower() for b in boundaries_local[:-1]]
    elif period == "week":
        week_start = (now_local - timedelta(days=now_local.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        n = now_local.weekday() + 1
        boundaries_local = [week_start + timedelta(days=d) for d in range(n + 1)]
        labels = [b.strftime("%a") for b in boundaries_local[:-1]]
    elif period == "month":
        month_start = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        n = (now_local - month_start).days + 1
        boundaries_local = [month_start + timedelta(days=d) for d in range(n + 1)]
        labels = [b.strftime("%-d") for b in boundaries_local[:-1]]
    else:
        raise ValueError(period)

    boundaries_utc = [b.astimezone(timezone.utc).isoformat() for b in boundaries_local]
    with get_conn() as conn:
        produced = _bucketed_kwh(conn, "system_readings", "lifetime_kwh", boundaries_utc)
        exported = _bucketed_kwh(conn, "system_readings", "grid_export_lifetime_kwh", boundaries_utc)

    return {"labels": labels, "produced_kwh": produced, "exported_kwh": exported}


def get_pge_summary() -> dict:
    now_local = datetime.now(LOCAL_TZ)
    today_str = now_local.strftime("%Y-%m-%d")
    week_start = (now_local - timedelta(days=now_local.weekday())).strftime("%Y-%m-%d")
    month_start = now_local.strftime("%Y-%m-01")
    year_start = now_local.strftime("%Y-01-01")

    with get_conn() as conn:
        def sum_since(start_date):
            row = conn.execute(
                "SELECT SUM(kwh_used) as kwh, SUM(cost_dollars) as cost FROM pge_usage WHERE usage_date >= ?",
                (start_date,),
            ).fetchone()
            return {"kwh_used": row["kwh"] or 0, "cost_dollars": round(row["cost"] or 0, 2)}

        return {
            "today": sum_since(today_str),
            "week": sum_since(week_start),
            "month": sum_since(month_start),
            "year": sum_since(year_start),
        }
