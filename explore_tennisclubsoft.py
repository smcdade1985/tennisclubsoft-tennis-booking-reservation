"""
Recon for RacquetClubSoft — reveals how court reservation actually works.

Loads the saved session (auth_tennisclubsoft.json) and opens a real browser.
While YOU click through the reservation flow manually, this script:

  1. Prints every meaningful network request (method + URL + POST body) live,
     so we can see the exact reservation endpoints and form fields.
  2. Records a full HAR (tennisclubsoft_recon.har) with request/response
     bodies embedded.
  3. Snapshots the current page (HTML + screenshot) every 20 seconds, so the
     reservation grid is captured whenever you're on it.

The single most valuable thing to capture is ONE real reservation: navigate to
the day you want, pick a court/time, add your partner, and confirm. The POST
that finalizes it is the request we need to replay at 7:00:00 AM. If you'd
rather not book a real court during recon, just go as far as the confirmation
screen and stop — but note we may then be missing the final submit payload.

When the window ends (or you close the browser), send me:
    tennisclubsoft_recon.har   +   the tennisclubsoft_snap_*.html for the reservation grid

    python explore_tennisclubsoft.py
"""
import asyncio
from urllib.parse import urlparse
from playwright.async_api import async_playwright

import site_config

BASE_URL       = site_config.BASE_URL
SITE_HOST      = urlparse(BASE_URL).netloc
AUTH_FILE      = "auth_tennisclubsoft.json"
HAR_FILE       = "tennisclubsoft_recon.har"
WINDOW_SECS    = 300   # 5 minutes to click through the flow
SNAPSHOT_EVERY = 20    # seconds between HTML/screenshot dumps

# Don't spam the log with static assets
SKIP_TYPES = {"image", "stylesheet", "font", "media", "manifest", "other"}


def on_request(req):
    if req.resource_type in SKIP_TYPES:
        return
    host = urlparse(req.url).netloc
    # Only care about the club's own domain
    if host != SITE_HOST:
        return
    line = f"[REQ] {req.method:4}  {req.url}"
    print(line)
    if req.method == "POST":
        data = req.post_data
        if data:
            print(f"        POST body: {data[:500]}")


def on_response(resp):
    # Surface status codes for .do endpoints (302 redirects matter a lot here)
    if ".do" in resp.url and SITE_HOST in resp.url:
        print(f"[RES] {resp.status}  {resp.url}")


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context(
            storage_state=AUTH_FILE,
            record_har_path=HAR_FILE,
            record_har_content="embed",
        )
        page = await context.new_page()
        page.on("request", on_request)
        page.on("response", on_response)

        # Land on the reservation area; adjust in-browser if it redirects.
        start_url = f"{BASE_URL}/home/reportView.do?id=124&workflow=true"
        print(f"Opening {start_url}")
        print("Log-in session loaded from", AUTH_FILE)
        print("\nNow click through a reservation manually. Watching network...\n")
        try:
            await page.goto(start_url, wait_until="domcontentloaded")
        except Exception as e:
            print(f"(navigation note: {e})")

        snapshots = WINDOW_SECS // SNAPSHOT_EVERY
        for i in range(1, snapshots + 1):
            await asyncio.sleep(SNAPSHOT_EVERY)
            try:
                await page.screenshot(path=f"tennisclubsoft_snap_{i:02d}.png", full_page=True)
                html = await page.content()
                with open(f"tennisclubsoft_snap_{i:02d}.html", "w", encoding="utf-8") as f:
                    f.write(html)
                print(f"  ...snapshot {i:02d} saved ({page.url})")
            except Exception as e:
                print(f"  ...snapshot {i:02d} skipped ({e})")

        print(f"\nWindow done. Writing {HAR_FILE}...")
        await context.close()   # flushes the HAR
        await browser.close()
        print(f"Done. Send me {HAR_FILE} and the relevant tennisclubsoft_snap_*.html.")


if __name__ == "__main__":
    asyncio.run(main())
