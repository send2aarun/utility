# Solar Dashboard — Architecture & Functionality

A private, free, no-subscription replacement for the paid SunStrong/SunPower monitoring app. Runs entirely as a single Docker container on your Synology DS218+, talking directly to your PVS6 over your home network. No Raspberry Pi, no cloud service, no subscription, nothing leaves your house except what you explicitly choose to send (PG&E CSV uploads, which you control by hand).

## What it actually does

- Shows live production (watts) and today/week/month/year/since-install totals, per panel as well as system-wide — panel-level detail SunPower's own consumer app never showed you.
- Shows live grid import/export (how much you're sending to or drawing from PG&E right now, and cumulative totals) — read straight from the PVS6's own meter, no PG&E account needed.
- Shows PG&E billing data (kWh and cost) once you manually upload a Green Button CSV export — entirely optional, and your PG&E password never touches this app.
- A history chart (hourly for today, daily for week/month) showing how much of your solar you used at home vs. sent to the grid.
- Sign-in with either your real Synology (DSM) account or a single shared password, or no login at all if you keep it LAN-only.
- Reachable from anywhere via your existing QuickConnect domain, once you've turned login on.

## System diagram

```
Your Synology DS218+  (one Docker container, --network host)
┌──────────────────────────────────────────────────────────────────┐
│                                                                    │
│   pvs6_poller.py  ──── background thread, polls every 5 min       │
│        │                                                          │
│        │ 1. resolve current IP via MAC/ARP (/proc/net/arp)        │
│        │ 2. HTTPS Basic Auth login (ssm_owner / last-5-of-serial) │
│        │ 3. GET /vars?match=inverter, /vars?match=meter           │
│        ▼                                                          │
│   ┌─────────────────┐   your PVS6, on home WiFi                  │
│   │  PVS6 LocalAPI   │◄──────── (IP changes often — MAC/ARP        │
│   │  192.168.4.x     │           lookup tracks it automatically)  │
│   └─────────────────┘                                            │
│                                                                    │
│   writes raw cumulative counters (not just instantaneous watts)   │
│        ▼                                                          │
│   ┌────────────────┐        ┌───────────────────┐                │
│   │  SQLite         │◄───────│  aggregation.py    │                │
│   │  data/solar.db  │        │  (period math)     │                │
│   └────────┬────────┘        └──────────┬─────────┘                │
│            │                            │                          │
│            │                            ▼                          │
│            │                 ┌────────────────────────┐            │
│            └────────────────►│  FastAPI (main.py)      │            │
│                               │  + NiceGUI dashboard    │            │
│                               │  (ui_dashboard.py)      │            │
│                               └───────────┬─────────────┘            │
│                                           │ port 8000               │
│   ┌────────────────┐                     │                        │
│   │ synology_auth.py │◄────────────────── │  login gate            │
│   │ (DSM webapi,      │  127.0.0.1:5001   │  (DSM account or        │
│   │  127.0.0.1)        │                  │   shared password)     │
│   └────────────────┘                     │                        │
│                                           │                        │
│   ┌────────────────┐                     │                        │
│   │ pge_import.py   │◄────────────────────┘  CSV upload           │
│   └────────────────┘                                              │
└──────────────────────────────────────────────────────────────────┘
             │
             │ DSM Reverse Proxy rule (port 8443, TLS via QuickConnect cert)
             ▼
  twinkle-star.direct.quickconnect.to:8443  ◄── eero port forward ◄── you, anywhere
```

## Component breakdown

**`Dockerfile` / `redeploy.sh`** — one image, one container, `--network host` (not the usual `-p 8000:8000` bridge mapping). Host networking was required, not optional: testing showed this NAS's Docker bridge network can't reliably loop back to the NAS's own services (DSM's login API specifically hung indefinitely through it, on both HTTP and HTTPS, regardless of port). A `CACHEBUST` build arg forces the code layer to always rebuild fresh, working around a caching bug seen on this NAS's Docker engine that otherwise silently kept serving stale code after updates.

**`app/database.py`** — SQLite (`data/solar.db`, bind-mounted so it survives rebuilds). Tables: `system_readings` (whole-system production/consumption per poll), `panel_readings` (per-panel), `pge_usage` (imported billing data), `panel_labels`. Schema migrations are additive and idempotent (`ALTER TABLE ... ADD COLUMN`, guarded by a `PRAGMA table_info` check), safe to run on every startup.

**`app/pvs6_poller.py`** — the background thread that actually talks to your hardware. Every 5 minutes: resolves the PVS6's current IP (see "self-healing IP tracking" below), logs in via Basic Auth, pulls per-panel and meter data, writes it to SQLite. Stores *cumulative lifetime counters* from the hardware (not just instantaneous watts) — this is the single most important design decision in the whole system (see below).

**`app/aggregation.py`** — turns raw counter readings into "today/week/month/year/since-install" numbers by diffing the counter between period-start and now. "Since install" is a special case: it reports the PVS6's raw counter value directly rather than diffing, since that counter already reflects true multi-year history the dashboard's own database doesn't need to have. Also computes the hourly/daily history buckets for the chart.

**`app/main.py`** — the FastAPI app. Exposes a small JSON API (`/summary`, `/panels`, `/grid/summary`, `/pge/summary`, `/health`) protected by a shared `API_KEY` header, and mounts the NiceGUI dashboard onto the same process/port. Configures logging so background poller messages actually show up in `docker logs`.

**`app/ui_dashboard.py`** — the actual page you look at. Tabbed layout (Overview / Panels / Grid / Billing) instead of one long scroll. Panels render as horizontal bars sized to relative output, so an underperforming panel is visually obvious. Login gate supports either mode (see below). Dark mode toggle. Auto-refreshes every 60 seconds.

**`app/synology_auth.py`** — validates a username/password against your real DSM accounts by calling DSM's own login API directly (`SYNO.API.Auth`) — the same mechanism DSM's own login page and other self-hosted tools on this NAS use. Requires a browser-style `User-Agent` header, discovered the hard way: DSM's login service silently stalls (never responds) to requests carrying Python's default `python-requests/x.x` signature.

**`app/pge_import.py`** — parses PG&E's Green Button CSV export format (tolerant column-matching, since PG&E's format varies). Aggregates same-day rows within one file, then *replaces* (never adds to) whatever's already stored for that date — makes re-uploading the same file, or uploading overlapping date ranges, always converge to the correct number instead of silently doubling.

## Key design decisions (and why)

- **Diff a cumulative counter, don't sum instantaneous watts.** The PVS6 reports a lifetime energy counter that only ever increases. "Production today" = counter now minus counter at midnight. This self-corrects for any polling gaps (WiFi drops, container restarts) automatically — you never lose accuracy from a missed poll, only from the specific hours a gap happened to overlap with.
- **MAC/ARP-first, proactive IP tracking.** Your PVS6 is on WiFi and, it turns out, changes IP multiple times a day via DHCP even while staying continuously connected. Rather than caching one IP and only reacting after it fails, the poller checks the current MAC→IP mapping via this host's own ARP table *before every single poll* — a local file read, not a network call — and switches immediately if it's changed. A slower full-subnet credential scan exists only as a last-resort fallback.
- **`--network host` for the whole container.** Required specifically so `synology_auth.py` can reach DSM's own login API at all — Docker's bridge network on this NAS couldn't hairpin back to the NAS's own services reliably.
- **PG&E credentials never touch this app.** You log into PG&E's real site yourself in a new tab, download your own CSV, and drag it into an upload box. No password is ever typed into, stored by, or transmitted through this dashboard or any script.
- **Idempotent everything.** Both the PG&E import and the PVS6 IP-discovery logic are designed so re-running them (accidentally or on purpose) never corrupts data — imports replace rather than add, and discovery always converges on the true current state.

## Security model

- **PVS6 connection**: HTTPS with certificate verification skipped (`verify=False`) — the PVS6 uses a self-signed cert, and this is a single LAN hop, same tradeoff SunStrong's own official tooling accepts.
- **Dashboard login**: either a real DSM account (validated live against DSM, no separate password to manage) or a single shared password (`DASHBOARD_PASSWORD`), gated behind a signed session cookie. Neither is required for LAN-only use.
- **Remote access**: only reachable from the internet once a login mode is configured, via your existing QuickConnect TLS certificate through a DSM reverse proxy rule, plus a port forward on your eero.
- **JSON API**: separate `API_KEY` header, independent of whatever the dashboard's login is set to.

## Known limitations

- If the PVS6 goes offline for a stretch (as happened during the WiFi troubleshooting today), the hours with no data simply can't be recovered afterward — "Today" and the history chart only reflect windows where a poll actually succeeded. "Since Install" is unaffected, since it reads the hardware's own true lifetime counter.
- The history chart only has data going back to whenever the poller first started running — building a full year of trend data just takes that year passing.
- The "Connection lost" WebSocket popup issue on the remote (reverse-proxied) connection was flagged but not yet confirmed fixed.
