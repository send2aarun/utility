# Solar Dashboard — replace the SunStrong app subscription

A private, no-subscription replacement for the old free SunPower/SunStrong
app. Pulls production data straight from your PVS6 monitoring box (including
**per-panel** production, which SunPower never showed homeowners), and your
usage/cost from PG&E. Shows now / today / week / month / year / since-install.
Only you and your spouse can access it.

The whole thing — polling the PVS6, storage, and the dashboard you look at —
runs as **one Docker container on your Synology**. No Mac, no Xcode, no app
store, no Raspberry Pi, no extra hardware at all. You open it in Safari and
add it to your Home Screen like an app.

## How it fits together

```
PVS6 (192.168.4.77 on your home WiFi)  <--polled every 5 min-->  Synology (single Docker container)
                                                                   FastAPI JSON API + NiceGUI dashboard
                                                                   + background PVS6 poller + SQLite database
                                                                          |
                                                               Safari on your + spouse's iPhone
                                                             (http://<synology-ip>:8000, "Add to
                                                              Home Screen" for an app-like icon)
```

Turns out your PVS6 answers directly on your home network (confirmed at
`192.168.4.77`), so there's no bridge device needed at all - the Synology
container talks to it directly. (Your firmware, build 61846, does require
login now - SunStrong added Basic Auth in a Sept 2025 update. That's already
handled: username `ssm_owner`, password = last 5 characters of your PVS
serial, `A0666`, both baked into `docker-compose.yml`/`redeploy.sh`.)

Everything lives in one folder here:

- **`backend/`** — the single FastAPI service (Docker) on your Synology
  DS218+ that does everything: polls the PVS6 directly in a background
  thread (`app/pvs6_poller.py`), stores history in SQLite, computes
  today/week/month/year/lifetime totals, and serves the dashboard itself
  (built with a Python UI framework called NiceGUI, mounted onto the same
  app/port — nothing extra to run).

(There are also `collector/` and `ios-app/` folders from earlier iterations
of this project - a standalone Raspberry Pi collector script and a native
SwiftUI app. Neither is needed anymore now that the PVS6 is reachable
directly and the dashboard runs as a web page; kept only for reference.)

## What you'll need to buy

- **A Raspberry Pi (or similar small always-on device) with two network
Nothing — your PVS6 is reachable directly on your home network, so the
Synology alone is enough. No Raspberry Pi, no bridge device, no purchase.

## Step 1: Your PVS6's connection details (already confirmed working)

- IP address: `192.168.4.77` (assigned by your router's DHCP - if it ever
  changes, see "If the PVS6's IP changes" below)
- Serial number: `ZT210885000549A0666` (from the sticker inside the unit)
- Auth username: `ssm_owner` (fixed, same for every PVS6)
- Auth password: `A0666` (the last 5 characters of the serial number)

These are already filled into `docker-compose.yml` and `redeploy.sh` in this
package. Firmware build 61846 (Sept 2025+) requires this login - SunStrong
added Basic Auth to the local API; without it every request returns
`403 Unauthorized`. This is all handled automatically by
`app/pvs6_poller.py`, which logs in and re-queries every 5 minutes.

### If the PVS6's IP changes

Routers can reassign IPs over time. If the dashboard stops getting new data,
check your router's device list for the current IP of the device with MAC
address `10:2c:6b:5d:74:30`, then either:
- Re-run `redeploy.sh` with the new IP as the 2nd argument:
  `sudo ./redeploy.sh YOUR_API_KEY <new-ip>`, or
- In your router's settings, reserve `192.168.4.77` permanently for that MAC
  address (DHCP reservation / static lease) so this never happens again -
  recommended.

## Step 2: Deploy the backend on your Synology

You're on the older "Docker" package (no Container Manager), so this uses
SSH + plain Docker commands - see `SYNOLOGY_DEPLOY.md` (Path B) for the full
walkthrough. Short version, from inside `/volume1/docker/solar-dashboard/backend`:

```
sudo docker build -t solar-dashboard .
sudo ./redeploy.sh YOUR_LONG_RANDOM_API_KEY
```

Confirm it's running:
```
sudo docker ps
sudo docker logs -f solar-dashboard-api
```
You should see both `Uvicorn running on http://0.0.0.0:8000` and
`Started PVS6 background poller for 192.168.4.77 (every 300s)`. Then from
any device on your home WiFi, visit `http://192.168.4.77:8000/` (using your
Synology's own IP, `192.168.4.20`, not the PVS6's) — wait a few minutes for
the first poll cycle, and you should see live production and per-panel data.

Data is stored in `backend/data/solar.db` (SQLite) — back this up along with
your other Synology data (Synology's Hyper Backup covers it automatically if
you already back up that share).

## Live grid import/export - no PG&E involved

You don't need PG&E's API to see how much you're sending to the grid live -
the PVS6's own consumption meter already measures this directly, and it's
part of every poll cycle. The dashboard's "Grid Import / Export" section
shows current export/import wattage plus today/week/month/year/lifetime
totals for both directions, updating every 5 minutes with everything else.
(PG&E's own API would only get you the same information with more hassle -
a domain, a paid-CA certificate, and an open port - see below if you still
want the official billing/cost data alongside it.)

## Step 3: Get your PG&E usage data (optional - for $ cost, not needed for live grid data)

This is entirely self-contained in the dashboard now - no terminal, and your
PG&E password never touches this app, the Synology, or me at any point:

1. Open the dashboard, scroll to **PG&E Grid Usage**, and click **Open PG&E ↗**
   - opens PG&E's real site in a new tab.
2. Log in there directly, on PG&E's own site, exactly like you always do.
3. Navigate to **Energy Usage Details → Green Button → Download My Data**,
   pick a date range (you can go back years), and download the CSV.
4. Come back to the dashboard tab and drag that CSV file into the upload box
   right below the PG&E link. It imports automatically and the numbers
   update within a couple seconds.

(The old `curl -X POST .../pge/import` command still works too if you ever
prefer the terminal - both paths call the same import code.)

This isn't real-time - PG&E doesn't offer a simple always-on API for
individuals without a formal third-party data agreement (domain name, paid
SSL certificate, port-forwarding a public-facing server) that's overkill for
a 2-person household. Re-download and re-drop the CSV monthly, or whenever
you get your bill, to keep it current. The live grid import/export numbers
above (from your PVS6 directly) already cover the "how much are we sending
to the grid right now" question without any of this.

## Step 4: Put it on your (and your spouse's) Home Screen

Nothing to build or install — the dashboard is already being served by the
same container you started in Step 2.

1. On your iPhone, open **Safari** (must be Safari, not Chrome, for this to
   work) and go to `http://<synology-ip>:8000/`.
2. Tap the **Share** icon → **Add to Home Screen**.
3. You now have a "Solar" icon that opens full-screen, no browser chrome —
   looks and feels like a native app.
4. Repeat on your spouse's phone. Same URL, nothing to configure per-device.

The page auto-refreshes its numbers every 60 seconds while open.

## What the dashboard shows

- **Producing right now**, updating every 60s.
- **Today / This Week / This Month / This Year / Since Install** totals.
- **Panels**: every individual panel's current output and totals, sorted
  weakest-first, highlighted red if a panel is producing well below the
  fleet average — the exact underperforming-panel visibility SunPower's
  consumer app deliberately left out.
- **Grid Import / Export**: live export/import wattage plus today/week/month/
  year/lifetime totals for both directions, straight from your PVS6's own
  meter - no PG&E account needed for this section.
- **PG&E Grid Usage**: official billing-period kWh and $ cost, once you've
  dropped in a CSV via the upload box (Step 3); otherwise says so.

There's no login screen — anyone on your home WiFi can view it, the same
trust level as most home dashboards (Home Assistant, etc). Say the word if
you'd like a simple password screen added.

## Away from home

Right now this only works on your home WiFi (the URL is your Synology's
local IP). If you want it to work from anywhere, the simplest no-cost option
is installing **Tailscale** on the Synology and on both iPhones — it gives
you a private, always-reachable address for the dashboard without opening
ports on your router or dealing with certificates. Ask if you'd like a
walkthrough for that once the basic setup is working.

## Cost so far

- Raspberry Pi + Ethernet adapter: ~$25-40, one-time.
- Everything else: $0/month, forever. No subscription to anyone.
