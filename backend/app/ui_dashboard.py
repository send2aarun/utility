"""
NiceGUI web dashboard - the human-facing UI, replacing the native iOS app.

Mounted directly onto the same FastAPI app/process as the JSON API (see
main.py) - one Docker container, one port, nothing extra to deploy.

Open http://<synology-ip>:8000/ in Safari on your iPhone, then
Share -> Add to Home Screen for an app-like icon that opens full-screen.

Layout: a live "producing right now" hero (production + grid flow combined,
since both are "what's happening this instant"), then a tabbed body -
Overview / Panels / Grid / Billing - instead of one long scrolling page, so
it behaves like an app rather than a report. Panels render as horizontal
bars (width = relative output) so a weak panel jumps out visually instead
of requiring you to compare numbers.

Login: two possible modes, controlled by env vars (session persists via a
signed cookie either way - see storage_secret in main.py). This matters
once the dashboard is reachable from the internet (QuickConnect / port
forwarding), not just your home WiFi.
  - SYNOLOGY_AUTH=1: sign in with a real DSM user account (username +
    password, checked against this NAS's own login via synology_auth.py) -
    same idea as GeoRoll's "Sign in with your Synology NAS account". Give
    your spouse her own DSM account and she can use that.
  - DASHBOARD_PASSWORD=<something>: the older single shared-password
    screen, kept for backward compatibility. Ignored if SYNOLOGY_AUTH is on.
  - Neither set: no login screen, open to anyone on your home WiFi - fine
    for LAN-only / Tailscale use.

PG&E data: you never type your PG&E password into anything here. The
"Open PG&E" link below opens PG&E's real site in a new tab where you log in
directly with them; after downloading your Green Button CSV there, you drag
it into the upload box on this page, which imports it straight into the
database - no terminal, no credentials handled by this app at all.
"""
import os
from datetime import datetime, timezone
from pathlib import Path

from nicegui import app, events, ui

from . import aggregation
from . import pge_import
from . import synology_auth

REFRESH_SECONDS = 60
INCOMING_DIR = Path(__file__).parent.parent / "data" / "incoming"
PGE_URL = "https://myaccount.pge.com/myaccount/s/understand-my-bill"
DASHBOARD_PASSWORD = os.environ.get("DASHBOARD_PASSWORD")
SYNOLOGY_AUTH = os.environ.get("SYNOLOGY_AUTH", "").strip().lower() in ("1", "true", "yes")
AUTH_REQUIRED = SYNOLOGY_AUTH or bool(DASHBOARD_PASSWORD)

PRIMARY = "#f59e0b"       # production orange
EXPORT_COLOR = "#22c55e"  # sending power to the grid - green
IMPORT_COLOR = "#f59e0b"  # drawing power from the grid - amber
WARN_COLOR = "#ef4444"    # underperforming panel - red


def _fmt_watts(w):
    if w is None:
        return "-- W"
    return f"{w / 1000:.2f} kW" if w >= 1000 else f"{w:.0f} W"


def _fmt_kwh(k):
    return "--" if k is None else f"{k:.1f} kWh"


def _fmt_time(iso):
    if not iso:
        return "never"
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    secs = int((datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds())
    if secs < 90:
        return f"{secs}s ago"
    if secs < 3600:
        return f"{secs // 60}m ago"
    return f"{secs // 3600}h ago"


def _history_chart_options(period: str) -> dict:
    """
    Stacked bar per hour (today) or day (week/month): bottom segment is kWh
    used directly at home, top segment is kWh sent to the grid - the two
    always add up to total production for that bucket, so the full bar
    height tells you production while the split tells you where it went
    (mirrors the "solar -> home / solar -> grid" story the reference apps
    show as an animated flow diagram, just as a chart instead).
    """
    hist = aggregation.get_history(period)
    produced = [v or 0 for v in hist["produced_kwh"]]
    exported = [v or 0 for v in hist["exported_kwh"]]
    used_at_home = [round(max(p - e, 0), 3) for p, e in zip(produced, exported)]
    return {
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
        "legend": {"data": ["Used at home", "Sent to grid"], "textStyle": {"fontSize": 11}, "top": 0},
        "grid": {"left": 40, "right": 8, "top": 34, "bottom": 24},
        "xAxis": {"type": "category", "data": hist["labels"], "axisLabel": {"fontSize": 10}},
        "yAxis": {"type": "value", "name": "kWh", "nameTextStyle": {"fontSize": 10}, "axisLabel": {"fontSize": 10}},
        "series": [
            {
                "name": "Used at home",
                "type": "bar",
                "stack": "total",
                "data": used_at_home,
                "itemStyle": {"color": PRIMARY},
            },
            {
                "name": "Sent to grid",
                "type": "bar",
                "stack": "total",
                "data": exported,
                "itemStyle": {"color": EXPORT_COLOR, "borderRadius": [4, 4, 0, 0]},
            },
        ],
    }


def _show_login():
    """
    Login gate. Session persists via NiceGUI's signed cookie
    (app.storage.user), keyed off storage_secret set in main.py - so once
    you log in on a device, you stay logged in there until the cookie
    expires or you clear it, same as any normal website login.

    Two modes: SYNOLOGY_AUTH checks a real DSM username/password (with a
    2FA code field that only appears if that account needs one), otherwise
    falls back to the single shared DASHBOARD_PASSWORD screen.
    """
    ui.add_head_html("""
        <meta name="viewport" content="width=device-width, initial-scale=1">
    """)
    ui.colors(primary=PRIMARY)
    with ui.column().classes("w-full max-w-sm mx-auto mt-24 gap-4 items-center p-4"):
        ui.icon("solar_power", size="40px").style(f"color:{PRIMARY}")
        ui.label("Solar Dashboard").classes("text-2xl font-bold")
        error_label = ui.label("").classes("text-red-500 text-sm text-center")

        if SYNOLOGY_AUTH:
            ui.label("Sign in with your Synology NAS account").classes("text-xs text-gray-500 -mt-2")
            user_input = ui.input("Synology username").classes("w-full")
            pw_input = ui.input("Password", password=True, password_toggle_button=True).classes("w-full")
            otp_input = ui.input("Verification code").classes("w-full")
            otp_input.set_visibility(False)

            def try_login():
                otp = otp_input.value if otp_input.visible else None
                status = synology_auth.verify_synology_login(user_input.value, pw_input.value, otp)
                if status == "ok":
                    app.storage.user["authenticated"] = True
                    ui.navigate.to("/")
                elif status == "otp_required":
                    otp_input.set_visibility(True)
                    error_label.text = "Enter the verification code from your authenticator app."
                else:
                    error_label.text = status

            user_input.on("keydown.enter", try_login)
            pw_input.on("keydown.enter", try_login)
            otp_input.on("keydown.enter", try_login)
            ui.button("Sign in", on_click=try_login).classes("w-full")
        else:
            pw_input = ui.input("Password", password=True, password_toggle_button=True).classes("w-full")

            def try_login():
                if pw_input.value == DASHBOARD_PASSWORD:
                    app.storage.user["authenticated"] = True
                    ui.navigate.to("/")
                else:
                    error_label.text = "Wrong password."

            pw_input.on("keydown.enter", try_login)
            ui.button("Log in", on_click=try_login).classes("w-full")


@ui.page("/")
def dashboard_page():
    if AUTH_REQUIRED and not app.storage.user.get("authenticated"):
        _show_login()
        return

    ui.add_head_html("""
        <meta name="apple-mobile-web-app-capable" content="yes">
        <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
        <meta name="apple-mobile-web-app-title" content="Solar">
        <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
    """)
    ui.colors(primary=PRIMARY)
    dark = ui.dark_mode()

    async def handle_pge_upload(e: events.UploadEventArguments):
        """
        Runs when a file is dropped into the PG&E upload box. Saves it, hands
        it to the same CSV parser used by the /pge/import API endpoint, and
        shows a success/failure notification. `refresh` (defined below) is
        looked up here at call time via closure, so it's fine that this
        function is defined before `refresh` appears later in this same
        page function - by the time a user actually uploads a file, the page
        has long since finished building and `refresh` already exists.
        """
        INCOMING_DIR.mkdir(parents=True, exist_ok=True)
        dest = INCOMING_DIR / e.file.name
        await e.file.save(dest)
        try:
            result = pge_import.import_csv(str(dest))
            msg = f"Imported {result['rows_imported']} day(s) of PG&E data"
            if result["rows_skipped"]:
                msg += f" ({result['rows_skipped']} row(s) skipped)"
            ui.notify(msg, type="positive")
        except Exception as ex:
            ui.notify(f"Import failed: {ex}", type="negative")
        refresh()

    with ui.column().classes("w-full max-w-3xl mx-auto p-3 gap-4"):
        # ---------- Header ----------
        with ui.row().classes("w-full items-center justify-between"):
            with ui.row().classes("items-center gap-2"):
                ui.icon("solar_power", size="26px").style(f"color:{PRIMARY}")
                ui.label("Solar Dashboard").classes("text-2xl font-bold")
            with ui.row().classes("items-center gap-1"):
                with ui.row().classes("items-center gap-1"):
                    ui.element("div").classes("w-2 h-2 rounded-full bg-green-500 animate-pulse")
                    updated_label = ui.label("").classes("text-sm text-gray-500")
                ui.button(icon="dark_mode", on_click=dark.toggle).props("flat round dense size=sm")
                if AUTH_REQUIRED:
                    def log_out():
                        app.storage.user["authenticated"] = False
                        ui.navigate.to("/")
                    ui.button(icon="logout", on_click=log_out).props("flat round dense size=sm")

        # ---------- Hero: everything happening right now, in one glance ----------
        with ui.card().classes("w-full items-center p-6 gap-1"):
            ui.label("Producing right now").classes("text-gray-500 text-sm")
            now_value = ui.label("-- W").classes("text-5xl font-bold").style(f"color:{PRIMARY}")
            grid_now_badge = ui.label("").classes("text-sm font-medium mt-1")
            self_consumption_label = ui.label("").classes("text-xs text-gray-500 mt-1")

        # ---------- Tabbed body ----------
        with ui.tabs().classes("w-full").props("dense indicator-color=primary active-color=primary") as tabs:
            tab_overview = ui.tab("Overview", icon="bar_chart")
            tab_panels = ui.tab("Panels", icon="grid_view")
            tab_grid = ui.tab("Grid", icon="swap_horiz")
            tab_billing = ui.tab("Billing", icon="receipt_long")

        with ui.tab_panels(tabs, value=tab_overview).classes("w-full"):
            with ui.tab_panel(tab_overview).classes("p-0"):
                with ui.row().classes("w-full gap-3 overflow-x-auto flex-nowrap pb-1"):
                    stat_labels = {}
                    for key, title, icon in [
                        ("today_kwh", "Today", "today"),
                        ("week_kwh", "This Week", "date_range"),
                        ("month_kwh", "This Month", "calendar_month"),
                        ("year_kwh", "This Year", "event"),
                        ("lifetime_kwh", "Since Install", "military_tech"),
                    ]:
                        with ui.card().classes("items-center p-4 gap-1").style("min-width:108px"):
                            ui.icon(icon).classes("text-gray-400")
                            ui.label(title).classes("text-gray-500 text-xs")
                            stat_labels[key] = ui.label("--").classes("text-lg font-semibold")

                with ui.card().classes("w-full p-3 gap-1 mt-1"):
                    with ui.row().classes("w-full items-center justify-between"):
                        ui.label("History").classes("font-semibold text-sm")
                        history_toggle = ui.toggle(
                            {"today": "Today", "week": "Week", "month": "Month"}, value="today"
                        ).props("dense")
                    history_chart = ui.echart(_history_chart_options("today")).classes("w-full h-56")

                    def _on_history_period_change():
                        history_chart.options.clear()
                        history_chart.options.update(_history_chart_options(history_toggle.value))
                        history_chart.update()

                    history_toggle.on_value_change(_on_history_period_change)

            with ui.tab_panel(tab_panels).classes("p-0"):
                panels_container = ui.column().classes("w-full gap-2")

            with ui.tab_panel(tab_grid).classes("p-0"):
                with ui.card().classes("w-full items-center p-4"):
                    ui.label("Right now").classes("text-gray-500 text-sm")
                    grid_now_label = ui.label("--").classes("text-3xl font-bold")
                grid_table_container = ui.column().classes("w-full gap-1 mt-3")

            with ui.tab_panel(tab_billing).classes("p-0"):
                with ui.card().classes("w-full p-4 gap-2"):
                    ui.label(
                        "1. Log in to PG&E directly on their site (never here) and download your "
                        "Green Button usage CSV. 2. Drop that file below to import it."
                    ).classes("text-sm text-gray-600")
                    ui.link("Open PG&E ↗", PGE_URL, new_tab=True).classes("text-blue-600 underline text-sm")
                    ui.upload(on_upload=handle_pge_upload, auto_upload=True, max_file_size=20_000_000) \
                        .props('accept=".csv"') \
                        .classes("w-full mt-2") \
                        .tooltip("Drop your PG&E Green Button CSV export here")
                pge_container = ui.column().classes("w-full gap-2 mt-3")

    def refresh():
        summary = aggregation.get_summary()
        grid = aggregation.get_grid_summary()

        now_value.text = _fmt_watts(summary["current_watts"])
        updated_label.text = f"updated {_fmt_time(summary['last_updated'])}"
        for key, label in stat_labels.items():
            label.text = _fmt_kwh(summary.get(key))

        if grid["exporting_now_watts"]:
            grid_now_badge.text = f"↗ Exporting {_fmt_watts(grid['exporting_now_watts'])} to the grid"
            grid_now_badge.style(f"color:{EXPORT_COLOR}")
        elif grid["importing_now_watts"]:
            grid_now_badge.text = f"↘ Importing {_fmt_watts(grid['importing_now_watts'])} from the grid"
            grid_now_badge.style(f"color:{IMPORT_COLOR}")
        else:
            grid_now_badge.text = "Balanced with the grid"
            grid_now_badge.style("color:inherit")

        today_prod = summary.get("today_kwh") or 0
        today_export = grid.get("exported_today_kwh") or 0
        if today_prod > 0:
            self_pct = max(0.0, min(100.0, (today_prod - today_export) / today_prod * 100))
            if self_pct >= 99.5:
                self_consumption_label.text = "Using all of today's solar directly at home"
            elif self_pct <= 0.5:
                self_consumption_label.text = "Exporting all of today's solar to the grid"
            else:
                self_consumption_label.text = f"Using {self_pct:.0f}% of today's solar directly at home, exporting the rest"
        else:
            self_consumption_label.text = ""

        history_chart.options.clear()
        history_chart.options.update(_history_chart_options(history_toggle.value))
        history_chart.update()

        # ---------- Panels tab ----------
        panels_container.clear()
        panels = aggregation.get_panel_summary()
        with panels_container:
            if not panels:
                ui.label("No panel data yet - check the collector on your Pi.").classes("text-gray-500")
            else:
                watts_list = [p["current_watts"] for p in panels if p["current_watts"] is not None]
                avg = sum(watts_list) / len(watts_list) if watts_list else 0
                max_w = max(watts_list) if watts_list else 0
                for p in panels:
                    watts = p["current_watts"]
                    low = avg > 0 and watts is not None and watts < avg * 0.7
                    bar_pct = (watts / max_w * 100) if (max_w and watts is not None) else 0
                    bar_color = WARN_COLOR if low else PRIMARY
                    with ui.card().classes("w-full p-3 gap-1"):
                        with ui.row().classes("w-full items-center justify-between"):
                            ui.label(p["label"]).classes("font-medium text-sm")
                            watts_label = ui.label(_fmt_watts(watts)).classes("font-semibold text-sm")
                            if low:
                                watts_label.style(f"color:{WARN_COLOR}")
                        with ui.element("div").classes("w-full bg-gray-200 dark:bg-gray-700 rounded-full h-2 overflow-hidden"):
                            ui.element("div").classes("h-2 rounded-full") \
                                .style(f"width:{bar_pct:.0f}%; background:{bar_color}")
                        with ui.row().classes("w-full justify-between text-xs text-gray-500 mt-1"):
                            ui.label(f"Today {_fmt_kwh(p['today_kwh'])}")
                            ui.label(f"Week {_fmt_kwh(p['week_kwh'])}")
                            ui.label(f"Month {_fmt_kwh(p['month_kwh'])}")
                            ui.label(f"Lifetime {_fmt_kwh(p['lifetime_kwh'])}")

        # ---------- Grid tab ----------
        if grid["exporting_now_watts"]:
            grid_now_label.text = f"Exporting {_fmt_watts(grid['exporting_now_watts'])}"
            grid_now_label.style(f"color:{EXPORT_COLOR}")
        elif grid["importing_now_watts"]:
            grid_now_label.text = f"Importing {_fmt_watts(grid['importing_now_watts'])}"
            grid_now_label.style(f"color:{IMPORT_COLOR}")
        else:
            grid_now_label.text = "Balanced"
            grid_now_label.style("color:inherit")

        grid_table_container.clear()
        with grid_table_container:
            with ui.row().classes("w-full justify-between text-xs text-gray-500 font-semibold px-1"):
                ui.label("")
                ui.label("Sent to grid")
                ui.label("Drawn from grid")
            for key, title in [
                ("today", "Today"), ("week", "This Week"),
                ("month", "This Month"), ("year", "This Year"),
                ("lifetime", "Since Install"),
            ]:
                with ui.card().classes("w-full p-3"):
                    with ui.row().classes("w-full justify-between items-center"):
                        ui.label(title).classes("text-sm")
                        with ui.row().classes("items-center gap-1"):
                            ui.icon("call_made", size="16px").style(f"color:{EXPORT_COLOR}")
                            ui.label(_fmt_kwh(grid.get(f"exported_{key}_kwh"))).classes("text-sm").style(f"color:{EXPORT_COLOR}")
                        with ui.row().classes("items-center gap-1"):
                            ui.icon("call_received", size="16px").style(f"color:{IMPORT_COLOR}")
                            ui.label(_fmt_kwh(grid.get(f"imported_{key}_kwh"))).classes("text-sm").style(f"color:{IMPORT_COLOR}")

        # ---------- Billing tab ----------
        pge_container.clear()
        pge = aggregation.get_pge_summary()
        has_data = any(pge[p]["kwh_used"] for p in pge)
        with pge_container:
            if not has_data:
                ui.label("No PG&E data imported yet - use the upload box above.").classes("text-gray-500")
            else:
                for period, title in [
                    ("today", "Today"), ("week", "This Week"),
                    ("month", "This Month"), ("year", "This Year"),
                ]:
                    d = pge[period]
                    cost = d["cost_dollars"]
                    if cost < 0:
                        cost_text, cost_color = f"Credit ${abs(cost):.2f}", EXPORT_COLOR
                    else:
                        cost_text, cost_color = f"${cost:.2f}", "inherit"
                    with ui.card().classes("w-full p-3"):
                        with ui.row().classes("w-full items-center justify-between"):
                            ui.label(title).classes("text-sm")
                            with ui.row().classes("items-center gap-3"):
                                ui.label(f"{d['kwh_used']:.1f} kWh").classes("text-sm text-gray-500")
                                ui.label(cost_text).classes("text-sm font-medium").style(f"color:{cost_color}")

    refresh()
    ui.timer(REFRESH_SECONDS, refresh)
