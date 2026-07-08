"""
Books a hard court on a tennis club's RacquetClubSoft platform for
8:00-9:30 PM the following Wednesday, adding a second player from the
PARTNERS roster (the default partner by default).

Run via Windows Task Scheduler at ~06:59:50, Wednesdays only. The
reservation window opens at exactly 7:00:00 AM for the date 7 days out, so
this script pre-warms a login, waits precisely for 7:00:00, then fires
through the hard-court priority list. If every court fails on the first
pass it keeps retrying briefly in case the server opened a beat late.

Usage:
    python book_ids.py                    # real run, default partner
    python book_ids.py --partner <key>    # real run, named partner instead
    python book_ids.py --dry-run          # log what would be submitted, no POSTs sent
    python book_ids.py --skip-weekday-check --dry-run   # test on a non-Wednesday
"""
import argparse
import csv
import logging
import sys
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import site_config
from login_session import login

# Log to both file and stdout so Task Scheduler captures results
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.FileHandler("booking.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.info

BASE_URL     = "<set in your local site_config.py>"
RESERVE_URL  = f"{BASE_URL}/home/newView.do"
TIMEZONE     = ZoneInfo("America/Montreal")

DAYS_AHEAD          = 7
BOOKING_START_TIME  = "20:00"                 # 8:00 PM
BOOKING_END_LABEL   = "21:30"                 # 9:30 PM, for the calendar event
BOOKING_DURATION    = "90|1.5 hours|1h30"     # 1.5 hours

# (court_number, item_id) — hard courts only, ascending order. Court #14's
# item id never appeared as bookable during recon, so it's excluded rather
# than guessed (see CLAUDE.md).
HARD_COURTS = [
    (1, 1), (2, 2), (3, 3), (4, 4), (5, 19), (6, 20), (7, 38), (8, 39),
    (9, 41), (10, 42), (11, 43), (12, 44), (13, 45),
]

YOUR_MEMBER_ID = "<your_member_id>"
YOUR_NAME      = "Your Name"

# Registered partners (member id + name + email for the calendar invite).
# Add more here as they come up. Select which one to use for a given run
# with --partner (defaults to DEFAULT_PARTNER below).
PARTNERS = {
    "default": {"member_id": "<member_id>", "name": "the default partner",
                "email": "partner@example.com"},
    "other": {"member_id": "<member_id_2>", "name": "the second partner",
              "email": "partner2@example.com"},
}
DEFAULT_PARTNER = "default"

RETRY_INTERVAL_SECS = 2
RETRY_TOTAL_SECS    = 30   # short — this is a race, not a slow-poll wait

HISTORY_FILE   = "booking_history.csv"
HISTORY_FIELDS = ["date_run", "target_date", "court_number", "time_slot", "status", "notes"]


def log_booking_history(target_date, court_number, time_slot, status, notes):
    for attempt in range(5):
        try:
            with open(HISTORY_FILE, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                if f.tell() == 0:
                    writer.writerow(HISTORY_FIELDS)
                writer.writerow([
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    target_date, court_number or "", time_slot, status, notes,
                ])
            log(f"  Booking history row appended ({status}).")
            return
        except PermissionError:
            if attempt < 4:
                log(f"  booking_history.csv locked -- retrying in 2s ({attempt + 1}/5)...")
                time.sleep(2)
            else:
                log("  Booking history append failed: file still locked after 5 attempts.")
        except Exception as e:
            log(f"  Booking history append failed: {e}")
            return


# ── Email notification ──────────────────────────────────────────────────────

GMAIL_ADDRESS = "your-notification-email@example.com"

def send_notification(subject, body, to_email=GMAIL_ADDRESS):
    import smtplib
    from email.mime.text import MIMEText
    try:
        from email_config import GMAIL_APP_PASSWORD
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"]    = GMAIL_ADDRESS
        msg["To"]      = ", ".join(to_email) if isinstance(to_email, list) else to_email
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
            smtp.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
            smtp.send_message(msg)
        log("  Email notification sent.")
    except Exception as e:
        log(f"  Email notification failed: {e}")


# ── Google Calendar ──────────────────────────────────────────────────────────

CALENDAR_TOKEN_FILE = "token.json"
CALENDAR_SCOPES     = ["https://www.googleapis.com/auth/calendar.events"]
CALENDAR_TIMEZONE   = "America/Montreal"

def create_calendar_event(target_date, court_number, player_name, player_email,
                           owner_name="Sean McDade"):
    """Creates the event and invites player_email (sends them a calendar invite)."""
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(CALENDAR_TOKEN_FILE, CALENDAR_SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            with open(CALENDAR_TOKEN_FILE, "w") as f:
                f.write(creds.to_json())

        summary = f"Tennis - Court #{court_number}"
        event = {
            "summary": summary,
            "description": f"Players: {owner_name} + {player_name}",
            "start": {"dateTime": f"{target_date}T{BOOKING_START_TIME}:00", "timeZone": CALENDAR_TIMEZONE},
            "end":   {"dateTime": f"{target_date}T{BOOKING_END_LABEL}:00",   "timeZone": CALENDAR_TIMEZONE},
            "attendees": [{"email": player_email}],
        }
        service = build("calendar", "v3", credentials=creds)
        created = service.events().insert(calendarId="primary", body=event,
                                           sendUpdates="all").execute()
        log(f"  Calendar event created: {summary!r} on {target_date} "
            f"{BOOKING_START_TIME}-{BOOKING_END_LABEL} (id={created.get('id')}), "
            f"invite sent to {player_email}.")
    except Exception as e:
        log(f"  Calendar event creation failed: {e}")


# ── Reservation POST ─────────────────────────────────────────────────────────

def build_form(court_item_id, court_number, target_date, partner_member_id, partner_name):
    """Multipart form fields for the newView.do reservation POST (see CLAUDE.md)."""
    match_type_bytes = "1|Réservation|Réservation".encode("latin-1")
    fields = {
        "id": "304",
        "form_in": "smarteform",
        "StyleNon": "",
        "Booking Duration": BOOKING_DURATION,
        "Court": f"{court_item_id}|#{court_number}|#{court_number}",
        "space": "",
        "Booking Date": target_date,
        "Booking Start Time": BOOKING_START_TIME,
        "DateDisplay": "",
        "League": "||",
        "Season": "4|2022|2022",
        "Draws": "||",
        "Flight": "||",
        "Team One": f"{YOUR_MEMBER_ID}|{YOUR_NAME}|{YOUR_NAME}",
        "Team_One_Auto": YOUR_NAME,
        "Team One Score": "0",
        "TableMiddle": "",
        "Team_Two_Auto": partner_name,
        "Team Two": f"{partner_member_id}|{partner_name}|{partner_name}",
        "Player_three_Auto": "",
        "Player_Four_Auto": "",
        "Team Two Score": "0",
        "Coach1": "0||",
        "FeeSplit": "Yes|Yes|Oui",
        "dividetext": "",
        "EmailNotice": "Email Pending|Email Pending|Email Pending",
        "SendWaitlistEmail": "No|No|No",
        "SendEmail": "Yes|Yes|Yes",
        "ShowUp": "No|No|No",
        "ShowUp2": "No|No|No",
        "ShowUp3": "No|No|No",
        "ShowUp4": "No|No|No",
        "ShowUp5": "No|No|No",
        "ShowUp6": "No|No|No",
        "RecordStatus": "Draft|Draft|Draft",
        "RecreateFees": "Yes|Yes|Yes",
        "RecordOwner": f"{YOUR_MEMBER_ID}|{YOUR_NAME}|{YOUR_NAME}",
        "Coach2": "0||",
        "lock1": "0",
        "Color2": "87CEEB",
        "Status": "Booked|Booked|Booked",
        "CheckBookingRules": "Yes|Yes|Yes",
        "EndStyle": "",
        "TennisPlayersList": "",
        "submitType": "Submitted",
    }
    # requests.files with (None, value) sends a plain form field (no filename),
    # which lets us pass raw non-UTF8 bytes for Match Type exactly as the
    # browser did, while everything else is a normal string field.
    files = {name: (None, value) for name, value in fields.items()}
    files["Match Type"] = (None, match_type_bytes)
    return files


def attempt_booking(session, court_item_id, court_number, target_date, partner_member_id,
                     partner_name, dry_run):
    files = build_form(court_item_id, court_number, target_date, partner_member_id, partner_name)
    if dry_run:
        log(f"  [dry-run] would POST court #{court_number} (item={court_item_id}) "
            f"for {target_date} {BOOKING_START_TIME}")
        return False
    resp = session.post(RESERVE_URL, files=files, allow_redirects=False)
    if resp.status_code == 302:
        return True
    log(f"  Court #{court_number}: rejected (status {resp.status_code}).")
    return False


def wait_until(target_dt):
    """Busy-wait with shrinking sleeps until target_dt (tz-aware)."""
    while True:
        remaining = (target_dt - datetime.now(TIMEZONE)).total_seconds()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 0.5))


def run_booking_round(session, target_date, partner_member_id, partner_name, dry_run):
    """Try every hard court once, in priority order. Returns the booked court number, or None."""
    for court_number, item_id in HARD_COURTS:
        log(f"Attempting court #{court_number} at {BOOKING_START_TIME} on {target_date}...")
        try:
            if attempt_booking(session, item_id, court_number, target_date, partner_member_id,
                                partner_name, dry_run):
                return court_number
        except requests.RequestException as e:
            log(f"  Request error on court #{court_number}: {e}")
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                         help="Build and log requests but never actually POST them.")
    parser.add_argument("--skip-weekday-check", action="store_true",
                         help="Run even if today isn't Wednesday (for testing).")
    parser.add_argument("--partner", choices=sorted(PARTNERS), default=DEFAULT_PARTNER,
                         help=f"Which registered partner to add (default: {DEFAULT_PARTNER}).")
    args = parser.parse_args()

    partner_member_id = PARTNERS[args.partner]["member_id"]
    partner_name = PARTNERS[args.partner]["name"]
    partner_email = PARTNERS[args.partner]["email"]

    today = date.today()
    if today.weekday() != 2 and not args.skip_weekday_check:  # Wednesday == 2
        log(f"Not a Wednesday ({today}), nothing to book. Exiting.")
        return
    target_date = (today + timedelta(days=DAYS_AHEAD)).isoformat()

    log(f"Booking run starting for target date {target_date}, partner={partner_name}"
        f"{' [DRY RUN]' if args.dry_run else ''}.")

    session = login(site_config.LOGIN_USER_ID, site_config.LOGIN_PASSWORD)
    log("Logged in.")

    if not args.dry_run:
        target_open = datetime.now(TIMEZONE).replace(hour=7, minute=0, second=0, microsecond=0)
        if datetime.now(TIMEZONE) < target_open:
            log(f"Waiting until {target_open.time()} to fire...")
            wait_until(target_open)
        log("Firing.")

    deadline = time.monotonic() + RETRY_TOTAL_SECS
    booked_court = None
    round_num = 0
    while True:
        round_num += 1
        log(f"--- Round {round_num} ---")
        booked_court = run_booking_round(session, target_date, partner_member_id, partner_name,
                                          args.dry_run)
        if booked_court or args.dry_run:
            break
        if time.monotonic() >= deadline:
            log(f"Retry window exhausted ({RETRY_TOTAL_SECS}s) -- giving up.")
            break
        time.sleep(RETRY_INTERVAL_SECS)

    if args.dry_run:
        log("Dry run complete -- no reservation was actually made.")
        return

    if booked_court:
        log(f"SUCCESS: booked court #{booked_court} for {target_date} "
            f"{BOOKING_START_TIME}-{BOOKING_END_LABEL}.")
        send_notification(
            subject=f"Tennis booked: {target_date} 8:00 PM, Court #{booked_court}",
            body=f"Booked Court #{booked_court} on {target_date}, 8:00-9:30 PM with {partner_name}.",
        )
        create_calendar_event(target_date, booked_court, partner_name, partner_email)
        log_booking_history(target_date, booked_court, BOOKING_START_TIME, "SUCCESS",
                             f"partner={partner_name}")
    else:
        log("FAILURE: no court available after all retries.")
        send_notification(
            subject=f"Tennis booking FAILED: {target_date}",
            body=f"Could not book any hard court for {target_date} 8:00-9:30 PM "
                 f"after {RETRY_TOTAL_SECS}s of retries.",
        )
        log_booking_history(target_date, None, BOOKING_START_TIME, "FAILURE", "no court available")


if __name__ == "__main__":
    main()
