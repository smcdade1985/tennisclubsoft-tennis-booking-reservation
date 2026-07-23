"""
One-time session capture for RacquetClubSoft.

Opens a real browser to the club login page. Log in manually within the
window; when the timer expires, your logged-in session (cookies) is saved to
auth_tennisclubsoft.json so the recon and booking scripts can reuse it
without storing your password anywhere.

Mirrors the old Activity Messenger save_auth.py, just pointed at the new club.

    python save_auth_tennisclubsoft.py
"""
import asyncio
from playwright.async_api import async_playwright

import site_config

BASE_URL   = site_config.BASE_URL
LOGIN_URL  = f"{BASE_URL}/home/login.do"
AUTH_FILE  = "auth_tennisclubsoft.json"
LOGIN_SECS = 180  # 3 minutes to log in manually


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()

        await page.goto(LOGIN_URL, wait_until="domcontentloaded")
        print(f"Browser open at {LOGIN_URL}")
        print(f"You have {LOGIN_SECS // 60} minutes to log in manually...")
        print("Tip: once logged in, click through to the court-reservation page")
        print("so the saved session lands somewhere useful.\n")

        for remaining in range(LOGIN_SECS, 0, -10):
            print(f"  {remaining} seconds remaining...")
            await asyncio.sleep(10)

        print(f"\nSaving storage state to {AUTH_FILE}...")
        await context.storage_state(path=AUTH_FILE)
        print(f"Done! {AUTH_FILE} saved.")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
