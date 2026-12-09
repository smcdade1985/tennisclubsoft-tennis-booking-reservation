"""
Books a hard court on a tennis club's RacquetClubSoft platform for
8:00-9:30 PM the following Wednesday, adding a second player from the
PARTNERS roster defined in the gitignored partners_config.py.

Run via Windows Task Scheduler at 06:58:00, Wednesdays only. The
reservation window opens at exactly 7:00:00 AM for the date 7 days out, so
this script pre-warms a login, re-checks the session ~10s before 7:00:00,
then fires through the hard-court priority list. If the server bounces a
request to error.do/login.do it logs in again and retries the same court.
If every court fails it keeps retrying for up to RETRY_TOTAL_SECS.

Usage:
    python book_tennisclubsoft.py                     # real run, default partner
    python book_tennisclubsoft.py --partner <key>     # real run, named partner from partners_config.py
    python book_tennisclubsoft.py --dry-run           # log what would be submitted, no POSTs sent
    python book_tennisclubsoft.py --skip-weekday-check --dry-run   # test on a non-Wednesday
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
import partners_config
from login_session import login, is_logged_in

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

BASE_URL     = site_config.BASE_URL
RESERVE_URL  = f"{BASE_URL}/home/newView.do"
# "My Booked Courts" — where a successful reservation POST redirects. Used to
# verify a booking really exists before we announce it / create a calendar event.
BOOKINGS_URL     = f"{BASE_URL}/home/reportView.do?id=166&history=clear"
SUCCESS_REDIRECT = "reportView.do?id=166"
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

YOUR_MEMBER_ID = partners_config.YOUR_MEMBER_ID
YOUR_NAME      = partners_config.YOUR_NAME

# Registered partners (member id + name + email for the calendar invite),
# loaded from the gitignored partners_config.py. Select which one to use
# for a given run with --partner (defaults to DEFAULT_PARTNER below).
PARTNERS = partners_config.PARTNERS
DEFAULT_PARTNER = partners_config.DEFAULT_PARTNER

RETRY_INTERVAL_SECS = 2
# Long enough to survive a re-login: on busy mornings a single login has
# taken 45-75s (2026-11-18, 2026-12-02).
RETRY_TOTAL_SECS    = 180
LOGIN_ATTEMPTS      = 3
# Seconds before 7:00:00 to re-check the session is still good, and the most
# that check may take -- it must never push the first POST past 7:00:00.
PRE_FIRE_CHECK_SECS    = 10
PRE_FIRE_CHECK_TIMEOUT = 5

# After the server accepts a court but the booking isn't on 'My Booked Courts'
# yet, keep rechecking that page this long before trying the next court: a
# swamped server can commit the booking a few seconds later, and moving on
# too early risks a second court for the same evening.
RECHECK_TOTAL_SECS    = 8
RECHECK_INTERVAL_SECS = 2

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

GMAIL_ADDRESS = partners_config.GMAIL_ADDRESS

GOOGLE_TOKEN_FILE = "token.json"
GMAIL_SEND_SCOPE  = "https://www.googleapis.com/auth/gmail.send"


def load_google_creds():
    """Loads token.json with whatever scopes it was granted, refreshing if needed."""
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request

    creds = Credentials.from_authorized_user_file(GOOGLE_TOKEN_FILE)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(GOOGLE_TOKEN_FILE, "w") as f:
            f.write(creds.to_json())
    return creds


def _send_via_smtp(msg):
    import smtplib
    from email_config import GMAIL_APP_PASSWORD
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
        smtp.send_message(msg)


def _send_via_gmail_api(msg):
    """HTTPS-based fallback: works even when Gmail refuses SMTP logins (e.g. from a VPN IP)."""
    import base64
    from googleapiclient.discovery import build

    creds = load_google_creds()
    if GMAIL_SEND_SCOPE not in (creds.scopes or []):
        raise RuntimeError("token.json lacks the gmail.send scope -- run setup_google_auth.py once")
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    service.users().messages().send(userId="me", body={"raw": raw}).execute()


def send_notification(subject, body, to_email=GMAIL_ADDRESS):
    """Tries SMTP, then the Gmail API. Returns True if either one delivered."""
    from email.mime.text import MIMEText
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"]    = GMAIL_ADDRESS
    msg["To"]      = ", ".join(to_email) if isinstance(to_email, list) else to_email
    for name, sender in (("SMTP", _send_via_smtp), ("Gmail API", _send_via_gmail_api)):
        try:
            sender(msg)
            log(f"  Email notification sent via {name}.")
            return True
        except Exception as e:
            log(f"  Email via {name} failed: {e}")
    log("  Email notification FAILED via every method.")
    return False


# ── Google Calendar ──────────────────────────────────────────────────────────

CALENDAR_TIMEZONE   = "America/Montreal"

def create_calendar_event(target_date, court_number, player_name, player_email,
                           owner_name="Sean McDade"):
    """Creates the event and invites player_email (sends them a calendar invite).

    Only ever call this after verify_booking() has confirmed the reservation.
    """
    try:
        from googleapiclient.discovery import build

        creds = load_google_creds()

        summary = f"Tennis - Court #{court_number}"
        event = {
            "summary": summary,
            "description": f"Players: {owner_name} + {player_name}",
            "start": {"dateTime": f"{target_date}T{BOOKING_START_TIME}:00", "timeZone": CALENDAR_TIMEZONE},
            "end":   {"dateTime": f"{target_date}T{BOOKING_END_LABEL}:00",   "timeZone": CALENDAR_TIMEZONE},
            "attendees": [{"email": player_email}],
        }
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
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


class SessionBroken(Exception):
    """The server bounced us to error.do / login.do: the session is dead, not the court."""


def is_session_error_url(url):
    return "error.do" in url or "login.do" in url


def attempt_booking(session, court_item_id, court_number, target_date, partner_member_id,
                     partner_name, dry_run):
    files = build_form(court_item_id, court_number, target_date, partner_member_id, partner_name)
    if dry_run:
        log(f"  [dry-run] would POST court #{court_number} (item={court_item_id}) "
            f"for {target_date} {BOOKING_START_TIME}")
        return False
    try:
        resp = session.post(RESERVE_URL, files=files, allow_redirects=False, timeout=90)
    except requests.Timeout:
        # The server may still commit this booking after we stop waiting, so a
        # timeout is "unknown", not "rejected" -- the caller verifies on My
        # Booked Courts before moving on to another court.
        log(f"  Court #{court_number}: POST timed out -- checking whether it went through.")
        return True
    location = resp.headers.get("Location", "")
    if resp.status_code == 302 and SUCCESS_REDIRECT in location:
        log(f"  Court #{court_number}: server returned success redirect ({location}).")
        return True
    if resp.status_code == 302 and is_session_error_url(location):
        log(f"  Court #{court_number}: redirected to {location!r} -- session looks broken.")
        raise SessionBroken(location)
    if resp.status_code == 302:
        log(f"  Court #{court_number}: unexpected redirect to {location!r} -- treating as rejected.")
    else:
        log(f"  Court #{court_number}: rejected (status {resp.status_code}).")
    return False


# ── Booking verification ─────────────────────────────────────────────────────

class UnconfirmedBooking(Exception):
    """Server claimed success but we couldn't load the bookings page to confirm it."""


def fetch_bookings_page(session):
    """HTML of 'My Booked Courts'. Raises if it can't be loaded or we're logged out."""
    resp = session.get(BOOKINGS_URL, timeout=90)
    resp.raise_for_status()
    if is_session_error_url(resp.url) or 'id="table"' not in resp.text:
        raise RuntimeError(f"unexpected bookings page (url={resp.url})")
    return resp.text


def _date_variants(target_date):
    """Strings identifying our booking's row. Confirmed format via a real test
    booking (2026-11-14): the Date/Time cell reads 'Monday November 16, 2026 21:30'.
    Date + start time, so a different booking on the same day can't match."""
    d = date.fromisoformat(target_date)
    return {
        f"{d:%B} {d.day}, {d.year} {BOOKING_START_TIME}",   # the format the site uses
        f"{d.isoformat()} {BOOKING_START_TIME}",            # fallback if the site changes
    }


def verify_booking(session, baseline_html, target_date):
    """True if 'My Booked Courts' now shows a new booking for target_date.

    Two independent signals (either is enough): the bookings table grew vs. the
    pre-race baseline, or the target date newly appears on the page. Raises
    UnconfirmedBooking if the page can't be fetched at all.
    """
    last_err = None
    for _ in range(3):
        try:
            html = fetch_bookings_page(session)
            break
        except Exception as e:
            last_err = e
            time.sleep(2)
    else:
        raise UnconfirmedBooking(f"could not load My Booked Courts: {last_err}")

    baseline = baseline_html or ""
    grew = baseline_html is not None and html.count('class="cell"') > baseline.count('class="cell"')
    new_date = any(v in html and v not in baseline for v in _date_variants(target_date))
    log(f"  Verification: table grew={grew}, target date newly listed={new_date}.")
    return grew or new_date


def wait_until(target_dt):
    """Busy-wait with shrinking sleeps until target_dt (tz-aware)."""
    while True:
        remaining = (target_dt - datetime.now(TIMEZONE)).total_seconds()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 0.5))


def fresh_session():
    """Log in and confirm the session works, retrying a few times. Raises on failure."""
    last_err = "still redirected to login.do/error.do"
    for attempt in range(1, LOGIN_ATTEMPTS + 1):
        try:
            session = login(site_config.LOGIN_USER_ID, site_config.LOGIN_PASSWORD)
            if is_logged_in(session):
                return session
        except requests.RequestException as e:
            last_err = repr(e)
        log(f"  Login attempt {attempt}/{LOGIN_ATTEMPTS} failed ({last_err}).")
    raise RuntimeError(f"login failed after {LOGIN_ATTEMPTS} attempts: {last_err}")


def recheck_booking(session, baseline_html, target_date, court_number):
    """Poll 'My Booked Courts' for up to RECHECK_TOTAL_SECS after an accepted
    POST whose booking didn't show up on the first look."""
    deadline = time.monotonic() + RECHECK_TOTAL_SECS
    while time.monotonic() < deadline:
        time.sleep(RECHECK_INTERVAL_SECS)
        log(f"  Court #{court_number}: rechecking My Booked Courts...")
        if verify_booking(session, baseline_html, target_date):
            return True
    return False


def run_booking_round(state, target_date, partner_member_id, partner_name, dry_run,
                      baseline_html, deadline):
    """Try every hard court once, in priority order.

    `state["session"]` is replaced with a fresh login whenever the server
    bounces us to error.do/login.do, and the same court is retried -- a
    broken session says nothing about whether the court is free.

    Returns the court number only once the booking is verified on 'My Booked
    Courts'; otherwise None. Propagates UnconfirmedBooking (stop -- retrying
    other courts could double-book).

    `state["accepted_unverified"]` lists courts the server accepted that never
    showed up (kept across rounds). While it's non-empty, 'My Booked Courts'
    is checked before every further POST, and the run stops as soon as a
    booking for the target date appears -- so a late-committing booking can't
    be followed by a second one.
    """
    pending = state.setdefault("accepted_unverified", [])
    i = 0
    while i < len(HARD_COURTS):
        court_number, item_id = HARD_COURTS[i]
        # Enforce the retry window before every court, not only between rounds:
        # at ~60s per response one round of 13 courts would run 10+ minutes.
        if not dry_run and time.monotonic() >= deadline:
            log(f"  Retry window exhausted before court #{court_number} -- stopping.")
            return None
        try:
            if pending and not dry_run:
                if verify_booking(state["session"], baseline_html, target_date):
                    log(f"  A booking for {target_date} appeared late (court(s) {pending} "
                        f"were accepted earlier) -- stopping before court #{court_number} "
                        f"to avoid a double booking.")
                    return pending[-1]
            log(f"Attempting court #{court_number} at {BOOKING_START_TIME} on {target_date}...")
            if attempt_booking(state["session"], item_id, court_number, target_date,
                                partner_member_id, partner_name, dry_run):
                if verify_booking(state["session"], baseline_html, target_date):
                    return court_number
                log(f"  Court #{court_number}: success redirect/timeout but booking not listed yet -- "
                    f"rechecking for up to {RECHECK_TOTAL_SECS}s before moving on.")
                if recheck_booking(state["session"], baseline_html, target_date, court_number):
                    log(f"  Court #{court_number}: booking appeared on recheck.")
                    return court_number
                log(f"  Court #{court_number}: still NOT on My Booked Courts after recheck -- "
                    f"moving on (will keep watching for it).")
                pending.append(court_number)
        except SessionBroken:
            state["session_errors"] += 1
            if time.monotonic() >= deadline:
                log("  Session broken and retry window exhausted -- not re-logging in.")
                return None
            log("  Re-logging in, then retrying the same court...")
            try:
                state["session"] = fresh_session()
                log("  Re-login OK.")
            except RuntimeError as e:
                log(f"  Re-login failed: {e}")
                return None
            continue  # same court, new session
        except requests.RequestException as e:
            log(f"  Request error on court #{court_number}: {e}")
        i += 1
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                         help="Build and log requests but never actually POST them.")
    parser.add_argument("--skip-weekday-check", action="store_true",
                         help="Run even if today isn't Wednesday (for testing).")
    parser.add_argument("--partner", choices=sorted(PARTNERS), default=DEFAULT_PARTNER,
                         help=f"Which registered partner to add (default: {DEFAULT_PARTNER}).")
    parser.add_argument("--test-email", action="store_true",
                         help="Just send a test notification email and exit.")
    args = parser.parse_args()

    if args.test_email:
        ok = send_notification("Tennis booker: test email",
                               "If you're reading this, booking notifications work.")
        sys.exit(0 if ok else 1)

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

    try:
        run(args, target_date, partner_member_id, partner_name, partner_email)
    except Exception as e:
        # Anything unexpected (login failure, network down, bug) must still
        # produce a failure email -- silence is the worst outcome here.
        log(f"FAILURE: run crashed: {e!r}")
        if not args.dry_run:
            send_notification(
                subject=f"Tennis booking FAILED: {target_date} (error)",
                body=f"The booking run for {target_date} 8:00-9:30 PM crashed:\n\n{e!r}\n\n"
                     f"No court was booked and no calendar event was created. "
                     f"See booking.log for details.",
            )
            log_booking_history(target_date, None, BOOKING_START_TIME, "FAILURE", f"crash: {e!r}")
        raise


def run(args, target_date, partner_member_id, partner_name, partner_email):
    session = fresh_session()
    log("Logged in.")

    # Snapshot 'My Booked Courts' before the race so we can tell a real new
    # booking from a bogus success redirect afterwards. A failure here is the
    # earliest sign of a broken session (2026-12-02), so log in again and retry.
    baseline_html = None
    for attempt in range(1, LOGIN_ATTEMPTS + 1):
        try:
            baseline_html = fetch_bookings_page(session)
            log("Baseline bookings page captured.")
            break
        except Exception as e:
            log(f"WARNING: could not capture baseline bookings page ({e}) "
                f"[attempt {attempt}/{LOGIN_ATTEMPTS}].")
            if attempt < LOGIN_ATTEMPTS:
                log("  Re-logging in before the race...")
                try:
                    session = fresh_session()
                except RuntimeError as login_err:
                    log(f"  Re-login failed: {login_err}")
    else:
        log("WARNING: no baseline; verification will rely on the date check only.")

    if not args.dry_run:
        target_open = datetime.now(TIMEZONE).replace(hour=7, minute=0, second=0, microsecond=0)
        if datetime.now(TIMEZONE) < target_open:
            # Re-check the session shortly before 7:00 so a stale/broken one is
            # replaced before the race rather than discovered during it.
            check_at = target_open - timedelta(seconds=PRE_FIRE_CHECK_SECS)
            if datetime.now(TIMEZONE) < check_at:
                log(f"Waiting until {check_at.time()} for pre-race session check...")
                wait_until(check_at)
                # A slow/erroring check proves nothing, so skip it and fire on the
                # current session (error.do handling covers a dead one mid-race).
                # Only a definite "logged out" answer is worth a re-login now.
                try:
                    ok = is_logged_in(session, timeout=PRE_FIRE_CHECK_TIMEOUT)
                except requests.RequestException as e:
                    log(f"  Pre-race session check gave no answer within "
                        f"{PRE_FIRE_CHECK_TIMEOUT}s ({type(e).__name__}) -- skipping it.")
                    ok = None
                if ok is None:
                    pass
                elif ok:
                    log("Pre-race session check OK.")
                else:
                    log("Pre-race session check FAILED -- re-logging in.")
                    try:
                        session = fresh_session()
                        log("  Re-login OK.")
                    except RuntimeError as e:
                        log(f"  Re-login failed ({e}); firing with the old session anyway.")
            if datetime.now(TIMEZONE) < target_open:
                log(f"Waiting until {target_open.time()} to fire...")
                wait_until(target_open)
        log("Firing.")

    deadline = time.monotonic() + RETRY_TOTAL_SECS
    state = {"session": session, "session_errors": 0, "accepted_unverified": []}
    booked_court = None
    round_num = 0
    try:
        while True:
            round_num += 1
            log(f"--- Round {round_num} ---")
            booked_court = run_booking_round(state, target_date, partner_member_id,
                                              partner_name, args.dry_run, baseline_html,
                                              deadline)
            if booked_court or args.dry_run:
                break
            if time.monotonic() >= deadline:
                log(f"Retry window exhausted ({RETRY_TOTAL_SECS}s) -- giving up.")
                break
            time.sleep(RETRY_INTERVAL_SECS)
        pending = state["accepted_unverified"]
        if not booked_court and pending:
            # Last look: an accepted court may have committed late.
            if verify_booking(state["session"], baseline_html, target_date):
                booked_court = pending[-1]
            else:
                raise UnconfirmedBooking(
                    f"server accepted court(s) {pending} but no booking ever appeared "
                    f"on My Booked Courts")
    except UnconfirmedBooking as e:
        log(f"UNCONFIRMED: server reported success but verification failed: {e}")
        send_notification(
            subject=f"Tennis booking UNCONFIRMED: {target_date} -- check manually",
            body=f"The server accepted a booking for {target_date} 8:00-9:30 PM, but the "
                 f"script could not load 'My Booked Courts' to confirm it ({e}).\n\n"
                 f"Please check the club site manually. No calendar event was created.",
        )
        log_booking_history(target_date, None, BOOKING_START_TIME, "UNCONFIRMED", str(e))
        return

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
        if state["session_errors"]:
            # A POST bounced to error.do might still have been processed, so
            # look once more before declaring failure.
            log(f"{state['session_errors']} session error(s) during the race -- "
                f"checking My Booked Courts before giving up...")
            try:
                found = verify_booking(state["session"], baseline_html, target_date)
            except UnconfirmedBooking as e:
                log(f"  Final check could not load the page: {e}")
                found = False
            if found:
                log("UNCONFIRMED: a booking for the target date appears on My Booked Courts, "
                    "but no attempt got a success redirect, so the court is unknown.")
                send_notification(
                    subject=f"Tennis booking UNCONFIRMED: {target_date} -- check manually",
                    body=f"Every attempt for {target_date} 8:00-9:30 PM got a session error, "
                         f"but a booking for that date now shows on 'My Booked Courts'. "
                         f"Please check the club site to see which court. "
                         f"No calendar event was created.",
                )
                log_booking_history(target_date, None, BOOKING_START_TIME, "UNCONFIRMED",
                                     "booking listed after session errors; court unknown")
                return
        errors = state["session_errors"]
        error_note = f" ({errors} session errors -- see booking.log)" if errors else ""
        log("FAILURE: no court available after all retries.")
        send_notification(
            subject=f"Tennis booking FAILED: {target_date}",
            body=f"Could not book any hard court for {target_date} 8:00-9:30 PM "
                 f"after {RETRY_TOTAL_SECS}s of retries{error_note}.",
        )
        notes = "no court available"
        if errors:
            notes += f"; {errors} session errors"
        log_booking_history(target_date, None, BOOKING_START_TIME, "FAILURE", notes)


if __name__ == "__main__":
    main()
