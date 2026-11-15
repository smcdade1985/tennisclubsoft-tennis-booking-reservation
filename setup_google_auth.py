"""
One-time setup: re-authorize token.json with BOTH scopes the booker needs:
  - calendar.events  (create the event + invite the partner)
  - gmail.send       (notification emails over HTTPS -- works even when Gmail
                      refuses SMTP app-password logins, e.g. from a VPN IP)

Reuses the OAuth client id/secret already stored in the existing token.json,
so no separate client-secrets file is needed. Opens a browser for consent.
The Gmail API must be enabled in that Google Cloud project (APIs & Services ->
Library -> Gmail API -> Enable) or sending will fail with a 403.

    python setup_google_auth.py
    python book_tennisclubsoft.py --test-email
"""
import json
import shutil

from google_auth_oauthlib.flow import InstalledAppFlow

TOKEN_FILE = "token.json"
SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.send",
]


def main():
    with open(TOKEN_FILE) as f:
        tok = json.load(f)
    client_config = {
        "installed": {
            "client_id": tok["client_id"],
            "client_secret": tok["client_secret"],
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": tok.get("token_uri", "https://oauth2.googleapis.com/token"),
            "redirect_uris": ["http://localhost"],
        }
    }
    shutil.copy(TOKEN_FILE, TOKEN_FILE + ".bak")
    flow = InstalledAppFlow.from_client_config(client_config, SCOPES)
    creds = flow.run_local_server(port=0)
    with open(TOKEN_FILE, "w") as f:
        f.write(creds.to_json())
    print(f"Done. {TOKEN_FILE} saved with scopes: {creds.scopes} (old one at {TOKEN_FILE}.bak)")


if __name__ == "__main__":
    main()
