"""
One-time (or occasional, manually-triggered) PG&E Green Button sync.

Logs into myaccount.pge.com with Playwright (a headless browser), downloads
your Green Button usage CSV, and imports it into the Solar Dashboard backend
- all without you ever pasting your PG&E password anywhere I (Claude) can
see it. Credentials are read from environment variables you set yourself,
directly on the Synology, at run time.

HONESTY UP FRONT: I built this from general knowledge of how PG&E's
Salesforce-based login page is typically structured, but I have not (and
cannot, and should not) test it against your actual account. Utility sites
commonly use CAPTCHA and/or two-factor authentication at login specifically
to block this kind of automation - if that's the case here, this script will
fail at the login step, and that's not fixable by adjusting selectors, it's
a hard wall. If it fails, run it with PGE_DEBUG=1 (see below), share the
screenshot/HTML dump it produces, and I'll either fix the selectors if it's
a simple mismatch, or confirm we need to fall back to the manual CSV
download (which always works, takes 2 minutes, and is what's documented as
Step 3 in the main README).

=== Setup (do this directly on the Synology, never tell me these values) ===

Set these environment variables before running (see run_example.sh):

    PGE_USERNAME        - your PG&E account username/email
    PGE_PASSWORD        - your PG&E account password
    BACKEND_API_KEY      - the same API key your dashboard backend uses
    BACKEND_URL          - e.g. http://192.168.4.20:8000 (default set below)
    PGE_DEBUG            - set to "1" to save a screenshot + HTML dump to
                            /output/debug/ on any failure, for troubleshooting
    PGE_DAYS_BACK         - how many days of history to fetch (default 90)

=== Running it ===

See README.md in this folder for the Docker build/run commands. Short
version, once your environment variables are set on the Synology:

    docker run --rm \\
      -e PGE_USERNAME \\
      -e PGE_PASSWORD \\
      -e BACKEND_API_KEY \\
      -e BACKEND_URL="http://192.168.4.20:8000" \\
      -e PGE_DEBUG=1 \\
      -v "$(pwd)/output:/output" \\
      pge-sync
"""
import os
import sys
import time
import traceback
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

PGE_LOGIN_URL = "https://myaccount.pge.com/myaccount/s/login"
# You'll likely need to fill this in yourself after logging in manually once
# and copying the URL of the "Green Button / Download My Data" page from
# your browser's address bar - PG&E's exact URL structure isn't something I
# can verify without an account. See README.md.
PGE_GREEN_BUTTON_URL = os.environ.get(
    "PGE_GREEN_BUTTON_URL",
    "https://myaccount.pge.com/myaccount/s/energyusage",  # best-guess placeholder, likely needs correcting
)

DOWNLOAD_DIR = Path("/output/downloads")
DEBUG_DIR = Path("/output/debug")


def debug_dump(page, label: str):
    if os.environ.get("PGE_DEBUG") != "1":
        return
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    ts = int(time.time())
    screenshot_path = DEBUG_DIR / f"{ts}_{label}.png"
    html_path = DEBUG_DIR / f"{ts}_{label}.html"
    try:
        page.screenshot(path=str(screenshot_path), full_page=True)
        html_path.write_text(page.content())
        print(f"[debug] Saved {screenshot_path} and {html_path}")
    except Exception as e:
        print(f"[debug] Failed to save debug info: {e}")


def login(page, username: str, password: str):
    page.goto(PGE_LOGIN_URL, wait_until="networkidle", timeout=30000)

    # Common Salesforce Experience Cloud login field IDs - PG&E's customer
    # portal (myaccount.pge.com/myaccount/s/...) is Salesforce-based, and
    # these are the standard field names for that platform's default login
    # component. If PG&E has customized their login form, these will need
    # adjusting - that's exactly what PGE_DEBUG=1 is for.
    try:
        page.fill("input#username", username, timeout=15000)
        page.fill("input#password", password, timeout=15000)
        page.click("button#Login, button[name='Login'], button[type='submit']", timeout=15000)
    except PlaywrightTimeoutError:
        debug_dump(page, "login_fields_not_found")
        raise RuntimeError(
            "Couldn't find the expected login fields. This usually means PG&E's login "
            "page has a different structure than expected, or is showing a CAPTCHA. "
            "Check the debug screenshot/HTML in /output/debug/."
        )

    # Wait for navigation away from the login page. If a CAPTCHA or MFA
    # prompt appears instead, we'll still be on a login-ish URL after this
    # timeout, which we treat as failure.
    try:
        page.wait_for_url(lambda url: "login" not in url.lower(), timeout=30000)
    except PlaywrightTimeoutError:
        debug_dump(page, "login_did_not_complete")
        raise RuntimeError(
            "Login did not complete - still on a login-like page after submitting. "
            "This is the likely CAPTCHA/MFA wall mentioned above. Check "
            "/output/debug/ for a screenshot of what's actually on screen."
        )


def download_green_button_csv(page) -> Path:
    page.goto(PGE_GREEN_BUTTON_URL, wait_until="networkidle", timeout=30000)

    # This part is the least certain - PG&E's exact Green Button UI (date
    # pickers, export button label/selector) isn't something I could verify
    # without an account. Adjust the selector below based on what
    # PGE_DEBUG=1 shows you, or describe the page to me and I'll adjust it.
    try:
        with page.expect_download(timeout=30000) as download_info:
            page.click("text=Download My Data", timeout=15000)
        download = download_info.value
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        dest = DOWNLOAD_DIR / download.suggested_filename
        download.save_as(str(dest))
        return dest
    except PlaywrightTimeoutError:
        debug_dump(page, "green_button_download_failed")
        raise RuntimeError(
            "Couldn't trigger the Green Button CSV download - the page layout probably "
            "doesn't match what this script expects. Check /output/debug/ for a "
            "screenshot, and share it with me to fix the selector."
        )


def import_to_backend(csv_path: Path, backend_url: str, api_key: str) -> dict:
    with open(csv_path, "rb") as f:
        resp = requests.post(
            f"{backend_url}/pge/import",
            headers={"x-api-key": api_key},
            files={"file": (csv_path.name, f, "text/csv")},
            timeout=30,
        )
    resp.raise_for_status()
    return resp.json()


def main():
    username = os.environ.get("PGE_USERNAME")
    password = os.environ.get("PGE_PASSWORD")
    api_key = os.environ.get("BACKEND_API_KEY")
    backend_url = os.environ.get("BACKEND_URL", "http://192.168.4.20:8000")

    missing = [n for n, v in [("PGE_USERNAME", username), ("PGE_PASSWORD", password), ("BACKEND_API_KEY", api_key)] if not v]
    if missing:
        print(f"Missing required environment variables: {', '.join(missing)}")
        print("Set these on the Synology before running - see this file's header comment.")
        sys.exit(1)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        try:
            print("Logging in to PG&E...")
            login(page, username, password)
            print("Login succeeded. Downloading Green Button CSV...")
            csv_path = download_green_button_csv(page)
            print(f"Downloaded: {csv_path}")
        except Exception:
            print("FAILED:")
            traceback.print_exc()
            browser.close()
            sys.exit(1)
        browser.close()

    print("Importing into the dashboard backend...")
    result = import_to_backend(csv_path, backend_url, api_key)
    print(f"Done: {result}")


if __name__ == "__main__":
    main()
