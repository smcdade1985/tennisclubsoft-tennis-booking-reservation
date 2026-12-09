"""
One-time setup: create or re-authorize token.json with BOTH scopes the
booker needs:
  - calendar.events  (create the event + invite the partner)
  - gmail.send       (notification emails over HTTPS -- works even when Gmail
                      refuses SMTP app-password logins, e.g. from a VPN IP)

Where the OAuth client id/secret come from:
  - token.json exists      -> reuses the client stored inside it.
  - fresh machine (no token.json) -> reads calendar_credentials.json, the
    "Desktop app" OAuth client JSON downloaded from Google Cloud Console
    (APIs & Services -> Credentials). Gitignored.

Opens a browser for consent. The Calendar API and Gmail API must both be
enabled in that Google Cloud project (APIs & Services -> Library), or calls
will fail with a 403.

    python setup_google_auth.py
    python book_tennisclubsoft.py --test-email
"""
import json
import os
import shutil
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

TOKEN_FILE   = "token.json"
CLIENT_FILE  = "calendar_credentials.json"
SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.send",
]


def load_client_config():
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE) as f:
            tok = json.load(f)
        shutil.copy(TOKEN_FILE, TOKEN_FILE + ".bak")
        print(f"Reusing the OAuth client from {TOKEN_FILE} (backup at {TOKEN_FILE}.bak).")
        return {
            "installed": {
                "client_id": tok["client_id"],
                "client_secret": tok["client_secret"],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": tok.get("token_uri", "https://oauth2.googleapis.com/token"),
                "redirect_uris": ["http://localhost"],
            }
        }
    if os.path.exists(CLIENT_FILE):
        print(f"No {TOKEN_FILE} yet -- using the OAuth client in {CLIENT_FILE}.")
        with open(CLIENT_FILE) as f:
            return json.load(f)
    sys.exit(f"Neither {TOKEN_FILE} nor {CLIENT_FILE} found. Download a 'Desktop app' "
             f"OAuth client JSON from Google Cloud Console and save it as {CLIENT_FILE}.")


def main():
    client_config = load_client_config()
    flow = InstalledAppFlow.from_client_config(client_config, SCOPES)
    creds = flow.run_local_server(port=0)
    with open(TOKEN_FILE, "w") as f:
        f.write(creds.to_json())
    print(f"Done. {TOKEN_FILE} saved with scopes: {creds.scopes}")


if __name__ == "__main__":
    main()
