"""
Scripted login for RacquetClubSoft.

Replaces the manual save_auth_tennisclubsoft.py capture for production runs:
JSESSIONID idle-times-out server-side well before next week's 7:00 AM race,
so a stored auth_tennisclubsoft.json can't be trusted on race day. This logs
in fresh via a plain POST (the login form has no CSRF token — just userId +
password) and returns an authenticated requests.Session ready to replay the
reservation POST.

Standalone test (does not save your password anywhere):
    python login_session.py
"""
import sys
import getpass
import requests

import site_config

BASE_URL  = site_config.BASE_URL
LOGIN_URL = f"{BASE_URL}/home/login.do"
CHECK_URL = f"{BASE_URL}/home/reportView.do?id=124&workflow=true"

# (connect, read) seconds. Without a timeout, requests waits forever on a
# hung server, which at 6:59 would silently eat the whole race.
TIMEOUT = (5, 20)


def login(user_id: str, password: str) -> requests.Session:
    session = requests.Session()
    session.get(LOGIN_URL, timeout=TIMEOUT)  # picks up the pre-auth JSESSIONID
    session.post(LOGIN_URL, data={"userId": user_id, "password": password}, timeout=TIMEOUT)
    return session


def is_logged_in(session: requests.Session) -> bool:
    resp = session.get(CHECK_URL, allow_redirects=True, timeout=TIMEOUT)
    return "login.do" not in resp.url


if __name__ == "__main__":
    try:
        user_id, password = site_config.LOGIN_USER_ID, site_config.LOGIN_PASSWORD
        print("Using credentials from site_config.py")
    except AttributeError:
        print("Credentials not found in site_config.py — enter them manually (not saved).")
        user_id = input("Email: ")
        password = getpass.getpass("Password: ")

    session = login(user_id, password)
    if is_logged_in(session):
        print("Login succeeded -- session is authenticated.")
        sys.exit(0)
    else:
        print("Login failed -- still redirected to login.do.")
        sys.exit(1)
