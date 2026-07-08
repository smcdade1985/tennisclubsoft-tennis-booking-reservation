"""
Scripted login for RacquetClubSoft.

Replaces the manual save_auth_ids.py capture for production runs: JSESSIONID
idle-times-out server-side well before next week's 7:00 AM race, so a stored
auth_ids.json can't be trusted on race day. This logs in fresh via a plain
POST (the login form has no CSRF token — just userId + password) and returns
an authenticated requests.Session ready to replay the reservation POST.

Standalone test (does not save your password anywhere):
    python login_session.py
"""
import sys
import getpass
import requests

BASE_URL  = "<set in your local site_config.py>"
LOGIN_URL = f"{BASE_URL}/home/login.do"
CHECK_URL = f"{BASE_URL}/home/reportView.do?id=124&workflow=true"


def login(user_id: str, password: str) -> requests.Session:
    session = requests.Session()
    session.get(LOGIN_URL)  # picks up the pre-auth JSESSIONID
    session.post(LOGIN_URL, data={"userId": user_id, "password": password})
    return session


def is_logged_in(session: requests.Session) -> bool:
    resp = session.get(CHECK_URL, allow_redirects=True)
    return "login.do" not in resp.url


if __name__ == "__main__":
    try:
        from site_config import LOGIN_USER_ID, LOGIN_PASSWORD
        user_id, password = LOGIN_USER_ID, LOGIN_PASSWORD
        print("Using credentials from site_config.py")
    except ImportError:
        print("site_config.py not found — enter credentials manually (not saved).")
        user_id = input("Email: ")
        password = getpass.getpass("Password: ")

    session = login(user_id, password)
    if is_logged_in(session):
        print("Login succeeded -- session is authenticated.")
        sys.exit(0)
    else:
        print("Login failed -- still redirected to login.do.")
        sys.exit(1)
