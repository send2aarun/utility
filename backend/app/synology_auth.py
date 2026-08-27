"""
Validates a username/password against this Synology's own DSM user
accounts, via DSM's own Web API - the same mechanism DSM's login page,
Synology's mobile apps, and other self-hosted tools on this NAS (e.g.
GeoRoll's "Sign in with your Synology NAS account" screen) use under the
hood. No separate user database, no separate password to remember: whoever
can log into DSM itself can log into this dashboard. Give your spouse her
own DSM user account (Control Panel -> User & Group) and she can sign in
with that.

This calls DSM's login API directly (SYNO.API.Auth, method=login) rather
than anything DSM-account-specific to this app - it's the documented,
public way any tool on your network is meant to authenticate against DSM.
Reference: https://kb.synology.com/en-global/DG/DSM_Login_Web_API_Guide

verify=False below skips validating DSM's TLS certificate identity (same
tradeoff already accepted for the PVS6 calls in pvs6_poller.py) - the
connection is still encrypted, just not identity-checked, which is a
reasonable tradeoff for a single LAN hop from this container to the NAS
it's running on.

SYNOLOGY_HOST defaults to "127.0.0.1": this container runs with
--network host (see redeploy.sh), so this really is the NAS itself, same as
any other process running directly on it - no Docker bridge network in the
way. (An earlier version of this comment blamed a Docker bridge hairpin-NAT
issue for this call hanging - that was ruled out once host networking still
didn't fix it. The real cause, confirmed by testing: DSM's login service
silently stalls/never-responds to requests whose User-Agent header looks
like a scripting library ("python-requests/x.x", requests' default) -
identical requests with a browser-style User-Agent (set below) get an
instant, correct response. So the fix is the header, not the network mode -
network host is still worth keeping since it's simpler/more reliable
overall, just wasn't the actual fix for this specific problem.)
"""
import os

import requests

SYNOLOGY_HOST = os.environ.get("SYNOLOGY_HOST", "127.0.0.1")
SYNOLOGY_PORT = os.environ.get("SYNOLOGY_PORT", "5001")

# DSM's login service silently stalls (never responds) to requests with
# Python's default User-Agent - see module docstring. A normal browser-style
# UA is what makes the difference; the rest of this string doesn't matter.
_BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

# https://kb.synology.com/en-global/DG/DSM_Login_Web_API_Guide
_ERROR_MESSAGES = {
    400: "Incorrect username or password.",
    401: "This account is disabled.",
    402: "This account isn't allowed to sign in here.",
    404: "Wrong verification code.",
}
_OTP_REQUIRED_CODES = {403, 406}


def verify_synology_login(account: str, password: str, otp_code: str | None = None) -> str:
    """
    Returns "ok" on success, "otp_required" if this DSM account has 2-step
    verification enabled and needs a code (caller should show a code field
    and call this again with it), or a human-readable error message string
    for anything else (wrong password, disabled account, unreachable NAS).
    """
    if not account or not password:
        return "Enter your Synology username and password."

    params = {
        "api": "SYNO.API.Auth",
        "version": "6",
        "method": "login",
        "account": account,
        "passwd": password,
        "session": "SolarDashboard",
        "format": "sid",
    }
    if otp_code:
        params["otp_code"] = otp_code

    try:
        resp = requests.get(
            f"https://{SYNOLOGY_HOST}:{SYNOLOGY_PORT}/webapi/auth.cgi",
            params=params,
            timeout=8,
            verify=False,
            headers=_BROWSER_HEADERS,
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.exceptions.RequestException as e:
        return f"Could not reach the Synology login service: {e}"

    if data.get("success"):
        return "ok"

    code = (data.get("error") or {}).get("code")
    if code in _OTP_REQUIRED_CODES:
        return "otp_required"
    return _ERROR_MESSAGES.get(code, f"Sign-in failed (error {code}).")
