# Deploying on your Synology DS218+ — step by step

This covers just the Synology half (Step 3 in the main README). Do this
after you've unzipped `solar-dashboard-v2-webapp.zip` (or later) on your
computer.

**Which set of instructions to follow:** Open **Package Center** on your
Synology and check what you have installed.
- If you have **Container Manager** → follow **Path A** below.
- If you only have the older **Docker** package (no Project/compose tab) →
  follow **Path B**. This is the common case on DSM 6.x or DSM 7.0/7.1 -
  Container Manager only exists from DSM 7.2 onward. Path B works on any
  DSM version and doesn't require upgrading anything.

---

# Path C: Remote access via QuickConnect + eero port forwarding

You already have QuickConnect working (`https://192-168-4-20.twinkle-star.direct.quickconnect.to:5001`
- that's DSM's own admin UI on its default port). This reuses the same
QuickConnect domain, but adds a *separate* port that forwards to the Solar
Dashboard container instead of DSM itself.

**Do this only after setting a `DASHBOARD_PASSWORD`** (see the top of
`redeploy.sh`) - once this is done, your dashboard is reachable by anyone on
the internet who has or guesses the URL, not just your home WiFi.

## C0. Redeploy with a password set

```
sudo ./redeploy.sh 715e43634e2f369653953d2b5a5ed18b6d294d280e411edc 192.168.4.77 A0666 YOUR_CHOSEN_PASSWORD
```
Confirm the log says "Dashboard login is ENABLED". Reload the dashboard on
home WiFi first to confirm the password screen shows up and your password
works, before moving on.

## C1. Reserve a static IP for the Synology (prerequisite)

Port forwarding rules point at a fixed IP - if DHCP ever reassigns the
Synology's address, the rule breaks silently. In the eero app: **Menu →
top-left icon → your Synology device → the gear/settings icon → look for
an IP reservation option** (eero calls this out under "Reservations & Port
Forwarding" - the reservation and the port forward are set up together on
the same screen for a device). Reserve `192.168.4.20` for the Synology.

## C2. Set up a certificate on the Synology (if you don't already have one)

1. **Control Panel → Security → Certificate.**
2. Check if a certificate already exists covering `twinkle-star.direct.quickconnect.to`
   (QuickConnect often already has one DSM manages automatically). If so,
   skip to C3.
3. If not: **Add → Add a new certificate → Get a certificate from Let's
   Encrypt** → enter `twinkle-star.direct.quickconnect.to` as the domain
   name. This needs port 80 briefly reachable from the internet to verify
   domain ownership - if it fails, tell me what error it shows and we'll
   adjust.

## C3. Create the reverse proxy rule

1. **Control Panel → Login Portal → Advanced → Reverse Proxy → Create.**
2. **Source**: Protocol `HTTPS`, Hostname `twinkle-star.direct.quickconnect.to`
   (or leave blank for "any"), Port `8443`. Enable HSTS if offered - fine
   to leave default.
3. **Destination**: Protocol `HTTP`, Hostname `localhost`, Port `8000`.
4. Save. Under the Custom Header tab (if present), add `WebSocket` support
   if there's a toggle for it - the dashboard uses a live WebSocket
   connection for auto-refresh, so this matters. (If you don't see this
   option, it's likely on by default in recent DSM versions - we'll find
   out when we test.)

## C4. Forward the port on eero

In the eero app, on the same Synology device screen as C1: **Reservations &
Port Forwarding → Open a port**. Forward:
- External port: `8443`
- Internal port: `8443`
- Internal IP: `192.168.4.20` (the Synology)
- Protocol: `TCP`

## C5. Test it

From a device NOT on your home WiFi (cellular data on your phone, e.g.),
visit:
```
https://twinkle-star.direct.quickconnect.to:8443/
```
You should see the password screen. Log in, confirm the dashboard loads and
auto-refreshes normally.

If anything in C2-C4 doesn't match what you see in your actual DSM/eero UI
(these menus shift between versions), describe or screenshot what you're
looking at and I'll adjust the steps - same as we did for the PVS6 setup.

---

# Path B: SSH + plain Docker commands (no Container Manager needed)

## B0. Get the `backend` folder onto the NAS

Same as step 1 below - use File Station to upload the `backend` folder to
`/volume1/docker/solar-dashboard/backend`. (Skip down to "B1" once done.)

## B1. Enable SSH

1. **Control Panel → Terminal & SNMP** → check **Enable SSH service** → Apply.
   (Default port 22 is fine.)

## B2. SSH in and build the image

From a terminal on your Mac Mini:
```bash
ssh your-admin-username@<synology-ip>
cd /volume1/docker/solar-dashboard/backend
sudo docker build -t solar-dashboard .
```
First build takes a few minutes (installs Python, FastAPI, NiceGUI inside
the image). You'll see a stream of build output; it should end without a
red "ERROR" line.

## B3. Run it

A helper script is included so you don't have to type the full command by
hand - `redeploy.sh` (already in the `backend/` folder you uploaded):

```bash
chmod +x redeploy.sh
sudo ./redeploy.sh YOUR_LONG_RANDOM_API_KEY_HERE
```

Pick any long random string for the API key (e.g. output of
`openssl rand -hex 24`) - write it down, you'll reuse it in the Raspberry Pi
collector script's `API_KEY` variable.

This builds the image, stops/removes any previous container by the same
name, and starts a new one with:
- port 8000 exposed
- `--restart unless-stopped` (survives reboots automatically)
- `./data` bind-mounted in, so your database persists across rebuilds

If you'd rather not use the script, the equivalent manual command is:
```bash
sudo docker run -d --name solar-dashboard-api --restart unless-stopped \
  -p 8000:8000 -e API_KEY="YOUR_KEY" -v "$(pwd)/data:/app/data" solar-dashboard
```

## B4. Verify

```bash
sudo docker ps                          # should show solar-dashboard-api, "Up"
sudo docker logs -f solar-dashboard-api # look for "Uvicorn running on http://0.0.0.0:8000"
```
Then from any device on your home WiFi, browse to
`http://<synology-ip>:8000/health` (expect `{"status":"ok"}`) and
`http://<synology-ip>:8000/` (the dashboard page).

You can also see and manage this container from the regular **Docker**
package GUI under the **Container** tab (start/stop/logs) - it was created
via SSH but shows up there too, since the GUI and CLI control the same
Docker engine.

## B5. Updating later

Whenever a file in `backend/app/` changes:
1. Re-upload the changed file(s) via File Station, overwriting the old ones.
2. SSH in, `cd /volume1/docker/solar-dashboard/backend`, run
   `sudo ./redeploy.sh YOUR_KEY` again. Your `data/solar.db` is untouched.

## B6. Firewall / port check (only if B4 fails)

- **Control Panel → Security → Firewall** — make sure a rule allows TCP
  port 8000 from your local network.
- Make sure nothing else is already using port 8000: `sudo docker ps -a`
  and `sudo netstat -tlnp | grep 8000` to check. If it's taken, change the
  left side of `-p 8000:8000` (e.g. `-p 8010:8000`) in the run command / script.

---

# Path A: Container Manager (DSM 7.2+)

## 0. Install Container Manager (skip if already installed)

1. Open **Package Center** on your Synology (via DSM in a browser, or the
   Synology Assistant).
2. Search **Container Manager** and install it. (If it's not offered, your
   DSM version is below 7.2 - use Path B above, or update DSM first via
   **Control Panel → Update & Restore**.)

## 1. Get the `backend` folder onto the NAS

Easiest way — File Station, no SSH needed:

1. In DSM, open **File Station**.
2. If you don't already have one, create a shared folder called `docker`
   (right-click in the left pane → **Create → Create New Shared Folder**).
3. Inside `docker`, create a folder named `solar-dashboard`.
4. Upload the whole `backend` folder (with `Dockerfile`, `docker-compose.yml`,
   `requirements.txt`, and the `app/` subfolder) into
   `docker/solar-dashboard/`. You can drag-and-drop from Finder directly into
   File Station's browser window, or use **Upload → Upload - Skip** for the
   zip and then right-click → **Extract → Extract Here**.

You should end up with this path on the NAS:
```
/volume1/docker/solar-dashboard/backend/Dockerfile
/volume1/docker/solar-dashboard/backend/docker-compose.yml
/volume1/docker/solar-dashboard/backend/requirements.txt
/volume1/docker/solar-dashboard/backend/app/...
```

## 2. Set your API key

1. In File Station, open `docker-compose.yml` for editing (double-click, or
   download → edit in a text editor → re-upload).
2. Find this line:
   ```yaml
   - API_KEY=CHANGE_ME_TO_A_LONG_RANDOM_STRING
   ```
3. Replace it with a long random string of your choosing — e.g. generate one
   with `openssl rand -hex 24` on any Mac/Linux terminal, or just mash the
   keyboard for 20+ characters. Save the file.
4. Write this value down — you'll need it again for the Raspberry Pi
   collector script (`pvs6_collector.py`, `API_KEY` variable).

## 3. Create the Container Manager project

1. Open **Container Manager → Project → Create**.
2. **Project name**: `solar-dashboard`.
3. **Path**: browse to `/docker/solar-dashboard/backend` (the folder
   containing `docker-compose.yml`).
4. **Source**: choose "Create docker-compose.yml" is NOT needed since you
   already have one — pick the option to use the existing
   `docker-compose.yml` found in that path (Container Manager auto-detects
   it once you select the folder).
5. Leave "Web Portal" off (not needed — we're not using Web Station).
6. Click through the summary screen and **Done**.
7. When asked, choose **Run this project after the wizard is finished**.

Container Manager will now build the image (installs Python + FastAPI +
NiceGUI inside it — first build takes a few minutes) and start the
container.

## 4. Verify it's running

1. In **Container Manager → Container**, you should see
   `solar-dashboard-api` with a green "Running" status.
2. Click it → **Details → Log** to check for errors (should show
   `Uvicorn running on http://0.0.0.0:8000`).
3. From any device on your home WiFi, open a browser to
   `http://<synology-ip>:8000/health` — should return `{"status":"ok"}`.
   (Find your Synology's IP in **Control Panel → Network → Network
   Interface**, or check your router's device list.)
4. Then visit `http://<synology-ip>:8000/` — you should see the "Solar
   Dashboard" page (it'll say "No panel data yet" until the Pi collector
   starts sending readings).

## 5. Make sure it survives reboots

The `docker-compose.yml` already sets `restart: unless-stopped`, which
Container Manager honors — the container will auto-start when the Synology
reboots, no extra step needed. You can double check under the container's
**Settings → Auto-restart** toggle is on.

## 6. (Recommended) give your Synology a fixed local IP

So `http://<synology-ip>:8000` never changes:

1. **Control Panel → Network → Network Interface** → note the current IP.
2. In your router's admin page, find the DHCP reservation / static lease
   section and reserve that IP for your Synology's MAC address.

## 7. Firewall check (only if step 4 fails)

If `http://<synology-ip>:8000/health` doesn't respond from another device:
1. **Control Panel → Security → Firewall** — make sure a rule allows
   TCP port 8000 from your local network (or that the firewall is off,
   common on home NAS setups).
2. Make sure nothing else on the NAS is already using port 8000 (Container
   Manager will fail to start the container if so — check the container's
   log for a "port already in use" error, and if needed change the left side
   of `"8000:8000"` in `docker-compose.yml` to a free port like `8010:8000`).

## Updating later

If you (or I) change any of the Python files in `backend/app/`:
1. Re-upload the changed files into `/docker/solar-dashboard/backend/app/`
   via File Station, overwriting the old ones.
2. In Container Manager → Project → `solar-dashboard` → **Action → Build**,
   then **Action → Restart**. This rebuilds the image with your changes and
   restarts the container — your data in `backend/data/solar.db` is
   untouched since it's a separate mounted folder.
