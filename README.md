# TennisClubSoft Booking

Automated court booking for a local tennis club on the
RacquetClubSoft platform. The club's site URL is configured locally in
`site_config.py` (gitignored) rather than committed here.

Every Wednesday at 7:00 AM the reservation window opens for the following
Wednesday, 7 days out. This script logs in just ahead of time, waits for the
window to open, and races to book a hard court for **8:00-9:30 PM** with a
second player. Once the booking is verified it sends an email notification,
creates a Google Calendar event (inviting the partner), and logs the outcome
to `booking_history.csv`.

> **Status:** active for the winter season (running since 2026-11-04). See
> `CLAUDE.md` for current state and detailed notes.

## How it works

- **Login.** Auth is cookie-based, obtained via a plain `requests` POST
  login — no browser needed for the booking race itself. A session that
  lands on the site's `error.do` page counts as logged out, not just one that
  is sent back to `login.do`.
- **Timing.** Task Scheduler starts the script at 06:58:00. It logs in,
  snapshots "My Booked Courts" as a baseline, re-checks the session at
  06:59:50 (giving up after 5s so it can never delay the race), and fires at
  exactly 07:00:00.
- **Booking.** Each attempt is a single `multipart/form-data` POST to
  `home/newView.do`. Hard courts #1-13 are tried in ascending order, in
  rounds, for up to 3 minutes.
- **Reading the response:**
  - `302` to "My Booked Courts" (`reportView.do?id=166`) — the server
    *claims* success. The script then re-loads that page and only counts it
    a success if the new booking actually appears (the server has returned
    false successes under heavy load).
  - `302` to `error.do` or `login.do` — the **session** is broken, not the
    court. The script logs in again and retries the same court.
  - `200` with an error message — that court was rejected; move to the next.
- **Outcomes and emails:**
  - **SUCCESS** — booking verified: email, calendar event, CSV row.
  - **FAILED** — no court booked (or the run crashed / couldn't log in).
  - **UNCONFIRMED** — the server accepted a booking but the script couldn't
    confirm which court, so check the club site manually. No calendar event
    is created.
- **Email delivery.** Gmail SMTP is tried first; if Gmail refuses it (it
  does while connected through a VPN), the script falls back to the Gmail API
  over HTTPS using `token.json`.
- Full protocol details (form fields, court/item-id mapping, timing
  behavior) are documented in `CLAUDE.md`.

## Setup

1. Install dependencies:
   ```
   pip install requests playwright google-api-python-client google-auth-oauthlib
   ```
   (Playwright is only needed for the one-time recon scripts, not the
   booking race itself.)

2. Copy the example config files and fill in real values — none of these
   are tracked in git:

   | Copy from | To | Contents |
   |---|---|---|
   | `site_config.example.py` | `site_config.py` | Club site URL + RacquetClubSoft login email/password |
   | `partners_config.example.py` | `partners_config.py` | Your member ID/name, Gmail notification address, and partner roster |
   | *(none)* | `email_config.py` | `GMAIL_APP_PASSWORD = "..."` for Gmail SMTP |
   | *(Google Cloud Console)* | `calendar_credentials.json` | "Desktop app" OAuth client JSON (APIs & Services → Credentials). Only needed to create `token.json` the first time. |

3. In that Google Cloud project, enable the **Google Calendar API** and the
   **Gmail API**.

4. Authorize Google access (Calendar events + sending email). This opens a
   browser and writes `token.json`:
   ```
   python setup_google_auth.py
   ```
   The booking script never starts this sign-in itself; it only reads
   `token.json`. Re-run this if `token.json` is lost or revoked.

5. Verify everything works:
   ```
   python login_session.py                   # club login
   python book_tennisclubsoft.py --test-email   # email delivery
   python book_tennisclubsoft.py --skip-weekday-check --dry-run   # full run, no bookings sent
   ```

## Usage

```
python book_tennisclubsoft.py                       # real run, default partner
python book_tennisclubsoft.py --partner <key>       # real run, named partner from partners_config.py
python book_tennisclubsoft.py --dry-run             # log what would be submitted, no POSTs sent
python book_tennisclubsoft.py --skip-weekday-check --dry-run   # test on a non-Wednesday
python book_tennisclubsoft.py --test-email          # send a test notification and exit
```

Scheduled runs use Windows Task Scheduler ("TennisClubSoft Booking"), firing
at 06:58:00 every Wednesday. Results go to `booking.log` and
`booking_history.csv`.

## Files

- `book_tennisclubsoft.py` — the production booking script.
- `login_session.py` — shared login/session-check helper.
- `setup_google_auth.py` — one-time Google authorization (writes `token.json`).
- `save_auth_tennisclubsoft.py`, `explore_tennisclubsoft.py` — one-time
  Playwright recon scripts used to capture the site's auth flow and
  reservation form.
- `CLAUDE.md` — detailed technical notes: platform recon, POST field
  reference, court/item-id mapping, and booking-window timing behavior.

Secrets, session files, recon captures (HAR/snapshots), and logs are all
gitignored — see `.gitignore`.
