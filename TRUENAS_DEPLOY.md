# Moving Solar Dashboard from the Synology to TrueNAS

Target: your Lenovo ThinkStation running TrueNAS SCALE Electric Eel (24.10),
`192.168.4.54`. This replaces the Synology deployment (per your call) rather
than running both.

TrueNAS SCALE's Apps system is Docker underneath (confirmed already for
Immich/WG Easy on this same box), and specifically supports installing a
"Custom App" **from your own Dockerfile** via a Compose YAML file — TrueNAS
builds the image itself, on the box, from source. No Docker Hub account, no
registry, nothing to push. That's the approach below.

## Step 1 — create two datasets

In the TrueNAS web UI: **Storage → tank → Add Dataset**, twice:
- `tank/apps/solar-dashboard/backend` — will hold the app's source code
- `tank/apps/solar-dashboard/data` — will hold the SQLite database (kept
  separate so app updates never touch your actual data)

## Step 2 — get the `backend` folder onto that dataset

Two ways to do this — pick whichever you're more comfortable with. Either
way, this is a **one-time file copy**, not an ongoing management step —
after this, everything else (start/stop/logs/updates/env vars) happens
entirely in the Apps web UI, no terminal needed.

**Option A — scp from your Mac Mini's own Terminal** (same pattern you've
already used all along for the Synology, just a new destination):
```bash
scp -O -r "<path to this session's solar-dashboard/backend folder>" root@192.168.4.54:/mnt/tank/apps/solar-dashboard/backend
```
(Swap `root` for whatever admin username you use to SSH into the TrueNAS
box, if different — SSH needs to be turned on under **System Settings →
Services → SSH** for this one copy, you can turn it back off afterward if
you'd rather not leave it running.)

**Option B — no SSH at all**: zip the `backend` folder, upload the zip via
the dataset's **Upload File** button in the TrueNAS UI (Datasets →
`solar-dashboard/backend` → the upload icon), then unzip it using TrueNAS's
own browser-based console (**System Settings → Shell**, built into the web
UI — not a separate SSH client/service) with `unzip <file>.zip -d .`.

Either way, verify it landed: the dataset should end up containing
`Dockerfile`, `requirements.txt`, and an `app/` folder with the `.py` files.

## Step 3 — install the Custom App

1. **Apps → Discover Apps**.
2. Click the **⋮** (three dots) next to the "Custom App" tile → **Install
   via YAML**.
3. Paste in `truenas-compose.yaml` (included alongside this file) — fill in
   the two placeholders first: a current-ish PVS6 IP (doesn't need to be
   exact, it self-corrects) and a password for the login screen.
4. Application name: `solar-dashboard`. Save / Install.
5. Watch the build log in the Apps UI — first build takes a minute or two
   (installing `nicegui`/`fastapi`/etc. via pip), then it should show
   **Running**.

## Step 4 — verify it's actually working

- Open `http://192.168.4.54:8000/` — you should hit the password screen,
  then the dashboard.
- In the Apps UI, open the running app's **Logs** tab and look for a line
  like `PVS6 poll OK: production=...` within the first ~5 minutes — that
  confirms it found your PVS6 over the MAC/ARP lookup, the same self-healing
  logic that's been running on the Synology.
- If instead you see `PVS6 not responding... falling back to a full scan`,
  give it a couple minutes — the fallback subnet scan is slower but should
  still find it once.

## Step 5 — decommission the Synology copy

Once you're confident the TrueNAS one is healthy (a day of real data is a
reasonable bar), on the Synology (Window 2, NAS SSH session):
```bash
sudo docker stop solar-dashboard-api
sudo docker rm solar-dashboard-api
```
Worth leaving the image and `/volume1/docker/solar-dashboard/backend/data`
folder in place for a week or two rather than deleting outright — cheap
insurance in case anything about the new setup needs a second look.

## What's different on TrueNAS vs. the Synology version

- **Login**: the "sign in with your Synology account" screen was specific to
  DSM's own login API — it has no TrueNAS equivalent built yet, so this
  deployment uses the plain shared-password login instead (`DASHBOARD_PASSWORD`
  in the compose file). A TrueNAS-native "sign in with your TrueNAS account"
  screen could be built the same way the DSM one was, as a later step, if
  you want it.
- **Remote access**: the Synology setup used DSM's own reverse proxy +
  QuickConnect certificate for `https://...:8443` from outside your home.
  TrueNAS doesn't have that same reverse-proxy feature, but you already have
  WireGuard VPN running on this exact box (`aarun.duckdns.org`) for Immich —
  the simplest path to remote access for the dashboard is almost certainly
  riding that same VPN tunnel rather than building a new public-facing setup.
  Not needed for today's move; worth a follow-up once the local deployment
  is confirmed solid.
- **Everything else** (the PVS6 polling logic, the database, the PG&E CSV
  import, the dashboard UI itself) is the exact same code, unchanged.
