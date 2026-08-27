"""
Background poller that talks to the PVS6 directly over your home network -
no Raspberry Pi or bridge device needed, since your PVS6 (firmware 61846+)
answers on its normal LAN IP.

Runs as a background thread inside this same container, started at FastAPI
startup (see main.py). Every POLL_INTERVAL_SECONDS it:
  1. Logs into the PVS6's local API (Basic Auth: user "ssm_owner", password =
     last 5 characters of the PVS serial number - see auth?login).
  2. Queries /vars?match=inverter (per-panel data) and /vars?match=meter
     (production + consumption meters).
  3. Writes straight into the same SQLite database the dashboard reads from
     (no HTTP round-trip - this runs in the same process).

Confirmed against a real PVS6 response (firmware build 61846, Sept 2025+
auth). Field names/paths are official, from SunStrong's own pypvs docs:
https://github.com/SunStrong-Management/pypvs/blob/main/doc/LocalAPI.md

IP tracking is MAC-address-first, not "stick with an IP until it breaks":
this particular PVS6's WiFi connection itself is solid (its eero activity
graph never stops moving) - it just periodically gets handed a new DHCP
lease, changing its IP multiple times a day while staying online the whole
time. So rather than reusing one cached IP until it eventually goes stale
enough to cause an outright failure, _refresh_ip_from_mac() checks the
current MAC->IP mapping before *every single poll*, and switches proactively
whenever it's changed - the device's own MAC address (10:2c:6b:5d:74:30 by
default, see PVS_MAC below) never changes even as its IP does.

Two layers, in order of preference:

  1. MAC/ARP lookup (fast, ~instant): this host's own ARP table
     (/proc/net/arp) usually already has a fresh MAC->IP mapping for it just
     from its ordinary network chatter (DHCP renewals, announcements) -
     reading that table is a local file read, not a network call, so this
     runs before every poll with no meaningful cost. If it's not already
     there, a fast sweep (a bare TCP SYN to every host on the subnet, not a
     full login attempt) makes this host's kernel issue ARP requests for
     anything it doesn't already know, then we check the table again. Only
     works because this container runs with --network host (see
     redeploy.sh) - a normal Docker bridge network has its own separate ARP
     table that wouldn't see the NAS's real one.
  2. Full credential-based subnet scan (slower, ~10-15s, only used as a
     last-resort fallback if a poll fails outright *despite* step 1 -
     see _rediscover()): tries the PVS6's own login credentials against
     every candidate address on the subnet; whichever one successfully
     authenticates is trusted as the real PVS6. Doesn't need MAC/ARP access
     at all, so this still works even if the ARP cache is somehow stale.

Either way, the discovered IP is cached to disk (PVS_IP_CACHE_PATH) so a
container restart also starts from the last-known-good address instead of
a possibly-stale env var default. A static IP reservation on your router is
still worth keeping as the first line of defense (avoids needing either of
these at all), and if the underlying device keeps dropping off the network
this often, that's genuinely worth investigating on its own (e.g. WiFi
signal strength, or switching it to a wired connection) - no amount of
discovery logic here fixes a device that's actually offline.
"""
import base64
import contextlib
import ipaddress
import json
import logging
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import requests
import urllib3

from .database import get_conn

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

log = logging.getLogger("pvs6_poller")

POLL_INTERVAL_SECONDS = int(os.environ.get("PVS_POLL_INTERVAL", "300"))
PVS_IP_CACHE_PATH = Path(__file__).parent.parent / "data" / "pvs_ip_cache.json"
ARP_TABLE_PATH = Path("/proc/net/arp")


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _pvs6_auth_header(password: str) -> dict:
    auth = base64.b64encode(f"ssm_owner:{password}".encode()).decode()
    return {"Authorization": f"basic {auth}"}


def _probe_ip(ip: str, password: str, timeout: float) -> bool:
    """True if `ip` answers the PVS6 login endpoint with these credentials."""
    try:
        resp = requests.get(
            f"https://{ip}/auth?login",
            headers=_pvs6_auth_header(password),
            timeout=timeout,
            verify=False,
        )
        return resp.status_code == 200 and "client_id" in resp.text
    except requests.exceptions.RequestException:
        return False


def _normalize_mac(mac: str) -> str:
    return mac.strip().lower().replace("-", ":")


def find_ip_by_mac(mac: str) -> str | None:
    """
    Checks this host's own ARP table for the IP currently mapped to `mac`.
    Near-instant since it's just reading a file, not making network calls -
    only meaningful because this container runs with --network host, so
    /proc/net/arp really is the NAS's own real ARP table, not an empty one
    belonging to an isolated Docker bridge network.
    """
    mac = _normalize_mac(mac)
    try:
        with ARP_TABLE_PATH.open() as f:
            next(f, None)  # header line: "IP address  HW type  Flags  HW address  Mask  Device"
            for line in f:
                fields = line.split()
                if len(fields) >= 4 and fields[3].lower() == mac:
                    return fields[0]
    except OSError:
        pass
    return None


def _arp_sweep(subnet: str, timeout: float = 0.3, max_workers: int = 100) -> None:
    """
    Fires a bare TCP connection attempt at every host in `subnet` purely to
    make this host's kernel issue ARP requests for addresses it doesn't
    already have cached - a SYN packet triggers L2 ARP resolution on its way
    out regardless of whether anything ever answers back, so this is much
    faster than a real login attempt against every host (no TLS handshake,
    no waiting for an actual HTTP response - a rejected/unanswered connect()
    still did its job). Results are discarded; find_ip_by_mac() is what
    actually reads the outcome afterward.
    """
    net = ipaddress.ip_network(subnet, strict=False)

    def _ping(ip: str) -> None:
        with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect_ex((ip, 443))

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        list(pool.map(_ping, (str(ip) for ip in net.hosts())))


def discover_pvs6_ip(subnet: str, password: str, exclude: str | None = None,
                      timeout: float = 2.0, max_workers: int = 40) -> str | None:
    """
    Scans every host in `subnet` (e.g. "192.168.4.0/24") in parallel and
    returns the first IP that successfully authenticates as the PVS6, or
    None if none found. `exclude` skips re-probing the address we already
    know just failed.
    """
    net = ipaddress.ip_network(subnet, strict=False)
    candidates = [str(ip) for ip in net.hosts() if str(ip) != exclude]
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_probe_ip, ip, password, timeout): ip for ip in candidates}
        for future in as_completed(futures):
            ip = futures[future]
            try:
                if future.result():
                    return ip
            except Exception:
                continue
    return None


def _load_cached_ip() -> str | None:
    try:
        return json.loads(PVS_IP_CACHE_PATH.read_text()).get("ip")
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None


def _save_cached_ip(ip: str) -> None:
    try:
        PVS_IP_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        PVS_IP_CACHE_PATH.write_text(json.dumps({"ip": ip, "saved_at": datetime.now(timezone.utc).isoformat()}))
    except OSError as e:
        log.warning("Could not save PVS6 IP cache: %s", e)


class PVS6Poller:
    def __init__(self, ip: str, password: str, subnet: str | None = None, mac: str | None = None):
        # Prefer a previously auto-discovered IP over the configured default,
        # in case the configured one is already stale from a past reassignment.
        self.ip = _load_cached_ip() or ip
        self.password = password
        # Subnet to scan when discovery is needed - defaults to the /24 of
        # whichever IP we're starting from (matches every setup seen so far).
        self.subnet = subnet or f"{'.'.join(self.ip.split('.')[:3])}.0/24"
        self.mac = mac
        self.session = requests.Session()
        self.session.verify = False

    def login(self):
        resp = self.session.get(
            f"https://{self.ip}/auth?login",
            headers=_pvs6_auth_header(self.password),
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def _refresh_ip_from_mac(self):
        """
        Checks the current MAC->IP mapping *before* every poll attempt,
        rather than only after a connection has already failed. The device
        stays continuously connected to WiFi (confirmed - its eero activity
        graph never stops moving), it just periodically gets handed a new
        DHCP lease, so this host's ARP table is essentially always fresh for
        it. That makes this the primary way we track its address - a fast
        local lookup, no network round-trip - instead of sticking with
        whatever IP we last used until it eventually goes stale enough to
        cause an outright failure. _rediscover() (the active ARP sweep +
        full subnet scan) still exists as a fallback for the rarer case
        where even this comes up empty.
        """
        if not self.mac:
            return
        found = find_ip_by_mac(self.mac)
        if found and found != self.ip:
            log.info("MAC/ARP lookup shows PVS6 is now at %s (was %s) - switching proactively", found, self.ip)
            self.ip = found
            _save_cached_ip(found)

    def _rediscover(self):
        log.warning("PVS6 not responding at %s - looking for it...", self.ip)

        if self.mac:
            found = find_ip_by_mac(self.mac)
            if not found:
                _arp_sweep(self.subnet)
                found = find_ip_by_mac(self.mac)
            if found and found != self.ip and _probe_ip(found, self.password, timeout=3):
                log.info("Found PVS6 via MAC/ARP lookup at %s (was %s)", found, self.ip)
                self.ip = found
                _save_cached_ip(found)
                return found
            log.warning("MAC/ARP lookup for %s didn't find it - falling back to a full scan of %s...",
                        self.mac, self.subnet)
        else:
            log.warning("No PVS_MAC configured - scanning %s (slower; set PVS_MAC to speed this up)...", self.subnet)

        found = discover_pvs6_ip(self.subnet, self.password, exclude=self.ip)
        if found:
            log.info("Found PVS6 at %s (was %s) - switching automatically", found, self.ip)
            self.ip = found
            _save_cached_ip(found)
        else:
            log.error("Could not find the PVS6 anywhere on %s - is it powered on/connected?", self.subnet)
        return found

    def query(self, match: str, cache: str) -> dict:
        resp = self.session.get(
            f"https://{self.ip}/vars",
            params={"match": match, "fmt": "obj", "cache": cache},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict) and "status" in data and data.get("status") not in (200, "200"):
            raise RuntimeError(f"PVS6 returned an error for match={match}: {data}")
        return data

    @staticmethod
    def parse_grouped(raw: dict) -> dict:
        """
        Turns {"/sys/devices/inverter/0/ltea3phsumKwh": "2922.78", ...} into
        {"0": {"ltea3phsumKwh": "2922.78", ...}, "1": {...}, ...}
        """
        grouped: dict = {}
        for key, value in raw.items():
            parts = key.split("/")
            # ['', 'sys', 'devices', 'inverter'|'meter', '<index>', '<field>']
            if len(parts) < 6:
                continue
            idx, field = parts[4], parts[5]
            grouped.setdefault(idx, {})[field] = value
        return grouped

    def poll_once(self):
        self._refresh_ip_from_mac()
        try:
            self.login()
        except requests.exceptions.ConnectionError:
            # The IP we have on file isn't answering at all (as opposed to
            # answering with an auth error, which would mean it's the right
            # box but wrong credentials) - most likely a DHCP reassignment.
            # Try to find the PVS6 elsewhere on the subnet before giving up.
            if not self._rediscover():
                raise
            self.login()
        inverter_raw = self.query("inverter", "idata")
        meter_raw = self.query("meter", "mdata")

        panels_by_idx = self.parse_grouped(inverter_raw)
        panel_list = []
        for idx, fields in panels_by_idx.items():
            watts = _f(fields.get("p3phsumKw"))
            panel_list.append({
                "serial": fields.get("sn") or f"inverter_{idx}",
                "current_watts": watts * 1000 if watts is not None else None,
                "lifetime_kwh": _f(fields.get("ltea3phsumKwh")),
                "temperature_c": _f(fields.get("tHtsnkDegc")),
                "voltage": _f(fields.get("vln3phavgV")),
            })

        meters_by_idx = self.parse_grouped(meter_raw)
        production_watts = production_lifetime = None
        consumption_watts = consumption_lifetime = None
        grid_export_lifetime = grid_import_lifetime = None
        for idx, fields in meters_by_idx.items():
            sn = fields.get("sn", "")
            model = fields.get("prodMdlNm", "")
            watts = _f(fields.get("p3phsumKw"))
            watts = watts * 1000 if watts is not None else None
            lifetime = _f(fields.get("netLtea3phsumKwh"))
            # Production meter serial/model ends in "p", consumption in "c".
            if sn.endswith("p") or model.endswith("p"):
                production_watts, production_lifetime = watts, lifetime
            elif sn.endswith("c") or model.endswith("c"):
                # p3phsumKw here is NET grid power: positive = importing from
                # grid, negative = exporting to grid (site producing more
                # than it's using). negLtea3phsumKwh / posLtea3phsumKwh are
                # separate always-increasing lifetime counters for each
                # direction - that's what lets us report "kWh sent to the
                # grid" for any period, same as we do for production.
                consumption_watts, consumption_lifetime = watts, lifetime
                grid_export_lifetime = _f(fields.get("negLtea3phsumKwh"))
                grid_import_lifetime = _f(fields.get("posLtea3phsumKwh"))

        ts = datetime.now(timezone.utc).isoformat()
        with get_conn() as conn:
            conn.execute(
                """INSERT INTO system_readings
                   (ts, current_watts, lifetime_kwh, consumption_current_watts, consumption_lifetime_kwh,
                    grid_export_lifetime_kwh, grid_import_lifetime_kwh)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (ts, production_watts, production_lifetime, consumption_watts, consumption_lifetime,
                 grid_export_lifetime, grid_import_lifetime),
            )
            for p in panel_list:
                conn.execute(
                    """INSERT INTO panel_readings (ts, serial, current_watts, lifetime_kwh, temperature_c, voltage)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (ts, p["serial"], p["current_watts"], p["lifetime_kwh"], p["temperature_c"], p["voltage"]),
                )

        log.info(
            "PVS6 poll OK: production=%sW consumption=%sW panels=%d",
            production_watts, consumption_watts, len(panel_list),
        )

    def run_forever(self):
        while True:
            try:
                self.poll_once()
            except Exception as e:
                log.error("PVS6 poll failed (will retry in %ss): %s", POLL_INTERVAL_SECONDS, e)
            time.sleep(POLL_INTERVAL_SECONDS)


def start_background_poller():
    """Called once at FastAPI startup. No-op (with a log warning) if PVS_IP /
    PVS_PASSWORD aren't configured yet, so the app still starts cleanly."""
    ip = os.environ.get("PVS_IP")
    password = os.environ.get("PVS_PASSWORD")
    subnet = os.environ.get("PVS_SUBNET")  # optional override, e.g. "192.168.4.0/24"
    # Defaults to this system's already-confirmed PVS6 MAC address. Set
    # PVS_MAC="" explicitly to disable MAC/ARP lookup and always use the
    # slower full subnet scan instead (e.g. if deploying for a different
    # PVS6 without knowing its MAC yet).
    mac = os.environ.get("PVS_MAC", "10:2c:6b:5d:74:30") or None
    if not ip or not password:
        log.warning("PVS_IP / PVS_PASSWORD not set - PVS6 polling is disabled until configured.")
        return None
    poller = PVS6Poller(ip, password, subnet=subnet, mac=mac)
    thread = threading.Thread(target=poller.run_forever, name="pvs6-poller", daemon=True)
    thread.start()
    log.info(
        "Started PVS6 background poller for %s (every %ss, MAC/ARP + subnet %s discovery if it goes unreachable)",
        poller.ip, POLL_INTERVAL_SECONDS, poller.subnet,
    )
    return poller
