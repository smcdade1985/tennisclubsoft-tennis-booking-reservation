# TennisClubSoft Booking

Automated court booking for a local tennis club on the
RacquetClubSoft platform. This is a fresh build for a new platform, but it
reuses proven scaffolding from a prior bot (`~/tennis-booking`, which targeted
a different site called Activity Messenger).

> **ACTIVE (re-enabled for winter season, runs since 2026-11-04).** The
> Task Scheduler job "TennisClubSoft Booking" fires Wednesdays at 06:58:00 (moved from 06:59:50 on 2026-12-08 after a slow
> login on 2026-12-02 ate the race window). The script logs in early,
> re-checks the session ~10s before 7:00, and re-logs in on any
> `error.do` redirect (a dead session, not a taken court).
>
> **Email notifications:** Gmail SMTP app-password login fails ("Connection
> unexpectedly closed" at AUTH) while ProtonVPN is connected — Google blocks
> it from the VPN exit IP. `send_notification` falls back to the Gmail API
> (HTTPS), which needs `token.json` to carry the `gmail.send` scope: run
> `python setup_google_auth.py` once, then `python book_tennisclubsoft.py
> --test-email`. Any non-verified outcome (all courts rejected, crash, login
> failure, unconfirmable booking) sends a FAILED/UNCONFIRMED email.

## Goal

**Wednesdays only.** Log in the instant the reservation window opens (7:00
AM) and grab any hard court for **8:00-9:30 PM the following Wednesday**
(7 days out — so the run day is always itself a Wednesday), adding a second
player (partner). On success, send a Gmail notification, create a Google
Calendar event, and log the outcome to CSV.

## Platform

- Site: URL is set as `BASE_URL` in the gitignored `site_config.py` (not
  committed here — see `site_config.example.py` for the shape).
- Software: **RacquetClubSoft by Jegysoft** — a server-rendered Java web app
  (Struts/Spring MVC style; URLs end in `.do`). Login is an email+password
  form POST; session is carried in a cookie. This is NOT a JS single-page app.
- **Confirmed via recon: raw HTTP is the way to go.** The reservation POST
  has no CSRF token, and auth is just two cookies (`JSESSIONID` and an
  org-specific session cookie named after the site's org path). A
  `requests.Session` replaying the POST below works — no browser needed for
  the race itself, which is a big speed win for a timed window.

## Booking rhythm (critical)

- Window opens **exactly 7 days ahead at 7:00:00 AM**.
  Example: to book Wednesday the 15th, you must reserve Wednesday the 8th at 7 AM.
- Target date math: `today + 7` (same weekday, next week).
- This is a **race**: pre-warm a logged-in session before 7:00:00, then fire
  the reservation request the instant the window flips. Design for a retry
  loop around 7:00:00 in case the server opens a beat late.

## Requirements

- **Two players**: book the court AND add a partner. Partner varies by
  booking — **not a specific individual** (an earlier assumption in this doc, now
  corrected); the default partner (name/member ID in the gitignored
  `partners_config.py`, confirmed via recon) plus other players to be
  specified. **Resolved via recon:** partner is not a fixed saved list —
  it's a live autocomplete search against the member directory. See
  "Reservation endpoint" below for the lookup mechanism and how it feeds
  the booking POST.
- **Notifications & logging** (port from the old bot, largely unchanged):
  - Gmail notification on success/failure (App Password in `email_config.py`)
  - Google Calendar event on success (OAuth `token.json`)
  - `booking_history.csv` structured outcome log

## Current state

Recon complete (2026-07-07). `save_auth_tennisclubsoft.py` +
`explore_tennisclubsoft.py` were run; captured `auth_tennisclubsoft.json`,
`tennisclubsoft_recon.har` (~10MB, gitignored), and 15 page snapshots. One
real reservation was completed during recon (Court #2, 2026-07-14 8:00 PM,
default partner) — a practice booking to capture the confirm POST, not the
real target date/partner.

`book_tennisclubsoft.py` is built and live-tested (2026-07-07): a full real
run (login → POST → success → email → calendar → CSV) booked **Court #1,
2026-07-14, 8:00-9:30 PM, default partner** — user cancels this manually
since the script has no cancellation feature. Windows Task Scheduler job
"TennisClubSoft Booking" is registered (Wednesdays, 06:58:00 AM, Interactive
logon — machine never sleeps so this is fine); next real scheduled run is
Wednesday 2026-07-08, targeting 2026-07-15.

**Real 7:00 AM races (winter 2026):** Nov 4, 11, 18 and 25 all booked
successfully at the opening. Lessons from them:
- The server is swamped at 7:00 — single requests (login included) have
  taken 45-75s (Nov 18, Dec 2), and Nov 11 returned a false success
  redirect (hence booking verification, see "Reservation endpoint").
- Dec 2 failed: login finished at 07:00:41 but left a session the server
  rejected; every request redirected to `error.do`, and the old code treated
  each as a taken court. Fixed 2026-12-08 (commit 2010739): earlier start
  (06:58), `error.do` = broken session → re-login and retry the same court,
  pre-race session check at 06:59:50 capped at 5s, retry window 30s → 180s.
  Dec 9 is the first race with this fix — still unproven in a real race.

- **Court eligibility for Bronze tier** (from the club's published chart):
  eligible windows are Mon-Fri 6:00-9:00 AM and 8:00-11:00 PM, apparently
  unrestricted on weekends. Critically, eligibility is checked against the
  booking's *end* time, not just start: `start + duration` must fall inside
  the window (e.g. an 8:30 AM start with the default 1hr duration fails
  because it ends at 9:30, past the 9 AM cutoff — this is what caused
  several rejections during recon, initially mistaken for a court-specific
  restriction). The production target, 8:00-9:30 PM, sits comfortably
  inside the evening window with margin to spare. Whether individual courts
  carry additional per-court tier restrictions beyond time-of-day is still
  unconfirmed, but court #2 at 8:00-9:00 PM was confirmed bookable during
  recon.

### Hard court item-ID mapping (confirmed via calendarDayView.do)

Court numbers are grouped by `calendar=` id: `id=7` → Hard Courts 1-8,
`id=143` → Hard Courts 9-14, `id=140` → Clay Courts 15-20 (excluded — user
wants hard courts only). Confirmed `item=` IDs (needed for the `Court` POST
field):

| Court # | item id | Court # | item id |
|---|---|---|---|
| #1  | 1  | #8  | 39 |
| #2  | 2  | #9  | 41 |
| #3  | 3  | #10 | 42 |
| #4  | 4  | #11 | 43 |
| #5  | 19 | #12 | 44 |
| #6  | 20 | #13 | 45 |
| #7  | 38 | #14 | **unconfirmed** — never appeared as bookable during the recon day fetch, excluded from the priority list rather than guessed |

### Booking priority (finalized)

- Target: every Wednesday (run day), booking the following Wednesday
  (`today + 7`), **8:00 PM start, 90-minute duration** (`Booking Duration`
  = `90|1.5 hours|1h30`, ends 9:30 PM).
- Court: any hard court, #1 through #13 in ascending order (no preference
  beyond "hard court" was given).
- Partner: chosen from a `PARTNERS` roster defined in the gitignored
  `partners_config.py` (each entry has a member ID, name, and email),
  selected per run via `--partner <key>` (defaults to `DEFAULT_PARTNER` if
  omitted). The scheduled Wednesday Task Scheduler run always uses the
  default since it passes no `--partner` flag; add more entries to
  `PARTNERS` in `partners_config.py` as needed. See
  `partners_config.example.py` for the expected shape.
- On success, the chosen partner is added as an attendee on the Google
  Calendar event (`sendUpdates="all"`), so they get a real calendar invite
  email to that address — not just your own notification email.

## Reservation endpoint (from recon)

- `POST <BASE_URL>/home/newView.do` (see `site_config.py` for `BASE_URL`),
  `multipart/form-data`, no CSRF token — auth is cookie-only
  (`JSESSIONID` + org session cookie from `auth_tennisclubsoft.json`).
- **Success**: HTTP `302` redirecting to `reportView.do?id=166&history=clear`
  — **necessary but NOT sufficient.** On 2026-11-11 (server swamped at 7:00,
  ~58s responses) a 302 came back yet no booking existed, and the script
  created a calendar event anyway. The booker now (a) requires the
  `Location` to contain `reportView.do?id=166` and (b) verifies by re-fetching
  that page ("My Booked Courts", rows are `<span class="cell">` inside
  `div#table`) and comparing to a pre-race baseline (cell count grew, or
  the Date/Time cell text — confirmed format `Monday November 16, 2026
  21:30` via a real test booking on 2026-11-14 — newly appears). Calendar event + success
  email fire only after verification; a false 302 just moves on to the next
  court.
- **Failure**: HTTP `200`, body contains
  `<h1 class="error" align="center">Error: The court is no longer available...`
  — this generic text fires for any rejection (slot taken, time-window
  violation, etc.), so don't rely on it to distinguish failure causes; use
  the status code for pass/fail.
- **Broken session**: HTTP `302` to `.../home/../home/error.do` (or to
  `login.do`). Says nothing about the court — the session is dead. The
  booker raises `SessionBroken`, logs in again, and retries the same court.
  Because such a POST *might* still have been processed, a run that saw
  session errors and booked nothing re-checks "My Booked Courts" before
  reporting failure, and sends UNCONFIRMED if the target date shows up.
- **Partner lookup** (one-time, not needed at race time — member IDs are
  stable): `GET <BASE_URL>/getFile?id=1494&type=text&source=report&program=tennis&searchStr=<query>`
  returns JSON like `[{"label":"<Full Name>","value":"<member_id>"}, ...]`.
  Look up a new partner's member ID once this way and add it to
  `partners_config.py` (never commit real names/IDs into tracked files).
- **Key POST fields** (multipart form-data):
  - `id=304`, `form_in=smarteform` — fixed form identifiers.
  - `Court` = `<item_id>|#<N>|#<N>` where `item_id` matches the `item=`
    query param on the slot's `newView.do` GET link (e.g. `2|#2|#2`).
  - `Booking Date` = `YYYY-MM-DD`, `Booking Start Time` = `HH:MM`.
  - `Booking Duration` — a real dropdown, not a constant: `30|0.5 hour|30min`,
    `60|1 hour|1h` (default, used during recon), `90|1.5 hours|1h30`
    (what production uses for the 8:00-9:30 PM target), `120|2 hours|2h`,
    `150|2.5 hours|2h30`.
  - `Team One` = `<your_member_id>|<Your Name>|<Your Name>`,
    `Team_One_Auto` = `<Your Name>`, `RecordOwner` = same as `Team One`.
  - `Team Two` = `<partner_member_id>|<Full Name>|<Full Name>`,
    `Team_Two_Auto` = `<Full Name>`.
  - `submitType=Submitted`, `Status=Booked|Booked|Booked`,
    `RecordStatus=Draft|Draft|Draft`, `CheckBookingRules=Yes|Yes|Yes`,
    `RecreateFees=Yes|Yes|Yes`, `FeeSplit=Yes|Yes|Oui`,
    `SendEmail=Yes|Yes|Yes`, `SendWaitlistEmail=No|No|No`,
    `ShowUp` through `ShowUp6` = `No|No|No`, `Season=4|2022|2022` (stale but
    unvalidated — works as-is), `Match Type=1|Réservation|Réservation`
    (accented text arrives as non-UTF8 bytes in the raw form — encode as
    the browser sent it, e.g. cp1252/latin-1, not utf-8).
  - Several other fields are present but empty/constant across every
    observed attempt: `StyleNon`, `space`, `DateDisplay`, `League`, `Draws`,
    `Flight`, `TableMiddle`, `Coach1`, `Coach2`, `dividetext`, `EndStyle`,
    `TennisPlayersList`, `lock1=0`, `Color2=87CEEB`,
    `EmailNotice=Email Pending|Email Pending|Email Pending`, score fields
    `=0`.

Full request/response detail lives in `tennisclubsoft_recon.har` (gitignored
— contains live session cookies and other members' names/IDs from the
autocomplete results, so don't extract that PII into any other file).

## Scripted login (session expiry — resolved)

`JSESSIONID` has no fixed cookie expiry, but Java web sessions typically
idle-timeout in 20-60 min server-side, so a `auth_tennisclubsoft.json`
captured today won't survive to next week's 7:00 AM race. Fixed with
`login_session.py`:
the login form (`POST /home/login.do`) has only two fields, `userId` and
`password`, no CSRF token — so logging in fresh via `requests` immediately
before the race works cleanly. Confirmed working 2026-07-07.

- Credentials live in `site_config.py` (gitignored; copy from
  `site_config.example.py` and fill in real values — never paste real
  credentials into chat/tickets/etc.).
- `login_session.py` exposes `login(user_id, password) -> requests.Session`
  and `is_logged_in(session, timeout=90) -> bool`. `is_logged_in` returns
  False if the check page lands on `login.do` **or** `error.do` (a login can
  "succeed" under load yet leave a session that only gets `error.do` —
  2026-12-02). All requests carry a 90s timeout; the booker's pre-race
  check passes `timeout=5`. Run it standalone
  (`python login_session.py`) to sanity-check credentials still work.

## What ports over from the old bot (`~/tennis-booking`)

Platform-agnostic, reuse with minimal changes:
- Gmail notifier (`send_notification`)
- Google Calendar event creation (`create_calendar_event`)
- `booking_history.csv` logging
- The priority-list config pattern (court/time preference order)

Must be rebuilt for RacquetClubSoft (site-specific):
- Auth capture, session validity check
- Slot discovery / availability read
- Reservation submission + partner selection

## Conventions

- Python 3.12, Playwright async API (for recon / any browser fallback).
- Secrets and sessions are gitignored: `auth_tennisclubsoft.json`, `token.json`,
  `email_config.py`, `site_config.py`, `partners_config.py`, `*.har`,
  snapshots. Never commit these — the HAR and auth file contain live login
  cookies, and `partners_config.py` contains your and your partners' names,
  member IDs, and personal emails.
- Scheduled runs will use Windows Task Scheduler at 06:58:00, **Wednesdays only**.
