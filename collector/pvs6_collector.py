"""
Runs on a small always-on device (Raspberry Pi) wired directly to the PVS6's
LAN1 "installer" port. Polls the PVS6's local DeviceList API, pulls out
system-level and per-panel (per-microinverter) data, and forwards it to the
Solar Dashboard backend running on your Synology.

Why a separate Pi and not just the Synology? The PVS6's local API only
answers on its LAN1 port, at a fixed address (172.27.153.1) that is NOT your
home network - it's an isolated installer network. The Pi has two network
legs: an Ethernet cable into PVS6 LAN1 (reaches 172.27.153.1), and WiFi (or a
second Ethernet port) on your home network (reaches the Synology). It's a
$15-40 one-time piece of hardware (Raspberry Pi Zero 2 W + USB Ethernet
adapter, or any spare Pi/mini PC with 2 network interfaces).

Setup on the Pi:
  1. Flash Raspberry Pi OS Lite (32 or 64-bit) with Raspberry Pi Imager.
     In the imager's settings (gear icon) set your home WiFi SSID/password
     and enable SSH before writing the card - no monitor/keyboard needed.
  2. Plug a USB-Ethernet adapter into the Pi, connect that to PVS6's LAN1 port.
  3. Boot the Pi, SSH in, then:
       sudo apt update && sudo apt install -y python3-pip
       pip3 install requests
  4. Copy this file (and pvs6-collector.service) onto the Pi.
  5. Edit the CONFIG section below (backend URL + API key).
  6. Test it once by hand: python3 pvs6_collector.py
  7. Install as a systemd service so it survives reboots (see
     pvs6-collector.service in this same folder).

If http://172.27.153.1/cgi-bin/dl_cgi?Command=DeviceList doesn't respond,
your PVS6 may be on newer firmware that moved to a session-authenticated
endpoint (/cgi-bin/dl_cgi/devices/list). Check with:
    curl -v http://172.27.153.1/cgi-bin/dl_cgi?Command=DeviceList
If that fails, see the troubleshooting note at the bottom of this file.
"""
import json
import logging
import time
from datetime import datetime, timezone

import requests

# ---------------- CONFIG ----------------
PVS_URL = "http://172.27.153.1/cgi-bin/dl_cgi?Command=DeviceList"
BACKEND_URL = "http://SYNOLOGY_IP:8000/ingest"   # <-- set your Synology's LAN IP
API_KEY = "CHANGE_ME_TO_A_LONG_RANDOM_STRING"     # <-- must match backend docker-compose.yml
POLL_INTERVAL_SECONDS = 300                        # every 5 minutes is plenty
REQUEST_TIMEOUT_SECONDS = 15                       # PVS6 can be slow (6-7s is normal)
# -----------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("pvs6_collector")


def fetch_devicelist() -> dict:
    resp = requests.get(PVS_URL, timeout=REQUEST_TIMEOUT_SECONDS)
    resp.raise_for_status()
    return resp.json()


def _to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_devicelist(data: dict) -> dict:
    """
    PVS6 returns: {"devices": [ {...}, {...}, ... ]}
    Each device has DEVICE_TYPE among "PVS", "Power Meter", "Inverter".
    Field names vary a bit by firmware; we check a few known aliases.
    Power in the raw JSON is typically in kW as a string (e.g. "1.234"),
    hence the *1000 conversions to watts. Lifetime energy is typically
    already in kWh.
    """
    devices = data.get("devices", [])

    system_watts = None
    system_lifetime_kwh = None
    consumption_watts = None
    consumption_lifetime_kwh = None
    panels = []

    for dev in devices:
        dtype = dev.get("DEVICE_TYPE", "")
        descr = (dev.get("DESCR") or "").upper()

        if dtype == "Power Meter":
            watts = _to_float(dev.get("p_3phsum_kw"))
            lifetime = _to_float(dev.get("net_ltea_3phsum_kwh") or dev.get("ltea_3phsum_kwh"))
            watts = watts * 1000 if watts is not None else None
            if "PRODUCTION" in descr:
                system_watts = watts
                system_lifetime_kwh = lifetime
            elif "CONSUMPTION" in descr:
                consumption_watts = watts
                consumption_lifetime_kwh = lifetime

        elif dtype == "Inverter":
            watts = _to_float(dev.get("p_3phsum_kw"))
            watts = watts * 1000 if watts is not None else None
            lifetime = _to_float(dev.get("ltea_3phsum_kwh"))
            serial = dev.get("SERIAL") or dev.get("serial") or dev.get("DESCR")
            panels.append({
                "serial": serial,
                "current_watts": watts,
                "lifetime_kwh": lifetime,
                "temperature_c": _to_float(dev.get("t_htsnk_degc")),
                "voltage": _to_float(dev.get("vln_3phavg_v")),
            })

    return {
        "ts": datetime.now(timezone.utc).isoformat(),
        "current_watts": system_watts,
        "lifetime_kwh": system_lifetime_kwh,
        "consumption_current_watts": consumption_watts,
        "consumption_lifetime_kwh": consumption_lifetime_kwh,
        "panels": panels,
    }


def send_to_backend(payload: dict):
    headers = {"x-api-key": API_KEY, "Content-Type": "application/json"}
    resp = requests.post(BACKEND_URL, headers=headers, data=json.dumps(payload), timeout=15)
    resp.raise_for_status()
    return resp.json()


def run_once():
    raw = fetch_devicelist()
    payload = parse_devicelist(raw)
    if payload["current_watts"] is None and not payload["panels"]:
        # Nothing usable parsed - dump raw JSON so you can adjust field names above.
        log.warning("Parsed no usable data. Raw response was: %s", json.dumps(raw)[:2000])
        return
    result = send_to_backend(payload)
    log.info(
        "Sent reading: %sW now, %d panels -> backend replied %s",
        payload["current_watts"], len(payload["panels"]), result,
    )


def main():
    log.info("Starting PVS6 collector, polling every %ss", POLL_INTERVAL_SECONDS)
    while True:
        try:
            run_once()
        except Exception as e:
            log.error("Poll failed: %s", e)
        time.sleep(POLL_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()

# ---------------- TROUBLESHOOTING ----------------
# If the classic endpoint above returns 403/404, your PVS6 firmware has moved
# to a newer, session-authenticated API. Community trackers of this change:
#   https://diysolarforum.com/threads/sunpower-system-replace-pvs6-with-enphase-gateway-plus-some-pvs6-hacks.108723/
# In that case you'll need to add a login step that POSTs credentials to get
# a session cookie, then include that cookie on the DeviceList request. The
# exact login endpoint has changed across firmware versions, so check the
# thread above for the version matching your PVS6 (Settings > System Info in
# the old SunStrong app, or the sticker inside the PVS6 cabinet, shows your
# firmware build number - yours was reported as 61846).
