"""
Solar Dashboard backend - FastAPI app.

Runs on your Synology (via Docker), all in one container:
  1. The PVS6 collector script (running on a Raspberry Pi wired to the PVS6's
     LAN1 port) POSTs readings to the JSON API here every few minutes.
  2. The human-facing dashboard (ui_dashboard.py, built with NiceGUI) is
     mounted onto this same app and served at "/" - just open
     http://<synology-ip>:8000/ in Safari on your phone.

The JSON API endpoints (used by the Pi collector, and available for your own
scripting) are protected by a shared API key (set API_KEY env var). The web
dashboard itself has no login - it's for viewing on your home WiFi, same
trust level as most home dashboards.
"""
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, UploadFile, File
from pydantic import BaseModel

from .database import init_db, get_conn
from . import aggregation
from . import pge_import
from .pvs6_poller import start_background_poller

# Without this, Python's root logger defaults to WARNING, so every
# log.info() call in this app (poller startup, "poll OK" confirmations,
# etc.) is silently dropped from `docker logs` - only log.error() calls
# would ever show up. That made it look like the poller wasn't running at
# all when it actually was working fine; this makes success messages
# visible too, not just failures.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s: %(message)s")

API_KEY = os.environ.get("API_KEY", "changeme")

app = FastAPI(title="Solar Dashboard API")


@app.on_event("startup")
def _startup():
    init_db()
    # Polls the PVS6 directly over your home network (see pvs6_poller.py).
    # No-ops with a log warning if PVS_IP/PVS_PASSWORD aren't set yet.
    start_background_poller()


def check_key(x_api_key: str | None = Header(default=None)):
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


# ---------- Data models ----------

class PanelReading(BaseModel):
    serial: str
    current_watts: float | None = None
    lifetime_kwh: float | None = None
    temperature_c: float | None = None
    voltage: float | None = None


class IngestPayload(BaseModel):
    ts: str | None = None  # ISO8601 UTC; defaults to "now" if omitted
    current_watts: float | None = None
    lifetime_kwh: float | None = None
    consumption_current_watts: float | None = None
    consumption_lifetime_kwh: float | None = None
    panels: list[PanelReading] = []


# ---------- Ingest (called by the Pi collector) ----------

@app.post("/ingest")
def ingest(payload: IngestPayload, x_api_key: str | None = Header(default=None)):
    check_key(x_api_key)
    ts = payload.ts or datetime.now(timezone.utc).isoformat()

    with get_conn() as conn:
        conn.execute(
            """INSERT INTO system_readings
               (ts, current_watts, lifetime_kwh, consumption_current_watts, consumption_lifetime_kwh)
               VALUES (?, ?, ?, ?, ?)""",
            (ts, payload.current_watts, payload.lifetime_kwh,
             payload.consumption_current_watts, payload.consumption_lifetime_kwh),
        )
        for panel in payload.panels:
            conn.execute(
                """INSERT INTO panel_readings (ts, serial, current_watts, lifetime_kwh, temperature_c, voltage)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (ts, panel.serial, panel.current_watts, panel.lifetime_kwh,
                 panel.temperature_c, panel.voltage),
            )
    return {"status": "ok", "panels_recorded": len(payload.panels)}


# ---------- Read endpoints (called by the iPhone app) ----------

@app.get("/summary")
def summary(x_api_key: str | None = Header(default=None)):
    check_key(x_api_key)
    return aggregation.get_summary()


@app.get("/panels")
def panels(x_api_key: str | None = Header(default=None)):
    check_key(x_api_key)
    return aggregation.get_panel_summary()


@app.get("/grid/summary")
def grid_summary(x_api_key: str | None = Header(default=None)):
    """Live grid import/export from the PVS6's own meter - no PG&E API involved."""
    check_key(x_api_key)
    return aggregation.get_grid_summary()


@app.get("/pge/summary")
def pge_summary(x_api_key: str | None = Header(default=None)):
    check_key(x_api_key)
    return aggregation.get_pge_summary()


@app.post("/pge/import")
async def pge_import_endpoint(file: UploadFile = File(...), x_api_key: str | None = Header(default=None)):
    check_key(x_api_key)
    incoming = Path(__file__).parent.parent / "data" / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    dest = incoming / file.filename
    with open(dest, "wb") as f:
        f.write(await file.read())
    result = pge_import.import_csv(str(dest))
    return result


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- Human-facing dashboard (NiceGUI, mounted onto this same app) ----------
# Import happens after all API routes are defined, and ui.run_with() must be
# the last thing that touches `app` - NiceGUI wraps it to add its own routes
# (including the "/" page defined in ui_dashboard.py) and websocket handling.
from nicegui import ui  # noqa: E402
from . import ui_dashboard  # noqa: E402,F401  (registers the "/" page)

ui.run_with(app, mount_path="/", storage_secret=API_KEY, show_welcome_message=False)
