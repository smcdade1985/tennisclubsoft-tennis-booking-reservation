# TennisClubSoft Booking

Automated court booking for a local tennis club on the
RacquetClubSoft platform. The club's site URL is configured locally in
`site_config.py` (gitignored) rather than committed here.

Every Wednesday at 7:00 AM the reservation window opens for the following
Wednesday, 7 days out. This script logs in just ahead of time, waits for the
window to open, and races to book a hard court for **8:00-9:30 PM** with a
second player, then sends a Gmail notification, creates a Google Calendar
event, and logs the outcome to `booking_history.csv`.

> **Status:** paused for the off-season. See `CLAUDE.md` for current state
> and re-enable instructions.

## How it works

- Auth is cookie-based, obtained via a plain `requests` POST login — no
  browser needed for the booking race itself.
- The reservation is a single `multipart/form-data` POST to
  `home/newView.do`. Success is a `302` redirect; failure is a `200` with a
  generic error message.
- Hard courts #1-13 are tried in ascending order until one succeeds.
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
   | *(none)* | `email_config.py` | `GMAIL_APP_PASSWORD = "..."` for the Gmail notifier |
   | *(none)* | `calendar_credentials.json` | Google Calendar OAuth client credentials (from Google Cloud Console) |

   On first run, the Calendar integration will prompt an OAuth login and
   save the resulting session to `token.json`.

3. Verify credentials work:
   ```
   python login_session.py
   ```

## Usage

```
python book_tennisclubsoft.py                       # real run, default partner
python book_tennisclubsoft.py --partner <key>       # real run, named partner from partners_config.py
python book_tennisclubsoft.py --dry-run             # log what would be submitted, no POSTs sent
python book_tennisclubsoft.py --skip-weekday-check --dry-run   # test on a non-Wednesday
```

Scheduled runs use Windows Task Scheduler ("TennisClubSoft Booking"), firing
at ~06:59:50 every Wednesday.

## Files

- `book_tennisclubsoft.py` — the production booking script.
- `login_session.py` — shared login/session-check helper.
- `save_auth_tennisclubsoft.py`, `explore_tennisclubsoft.py` — one-time
  Playwright recon scripts used to capture the site's auth flow and
  reservation form.
- `CLAUDE.md` — detailed technical notes: platform recon, POST field
  reference, court/item-id mapping, and booking-window timing behavior.

Secrets, session files, recon captures (HAR/snapshots), and logs are all
gitignored — see `.gitignore`.
