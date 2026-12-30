"""Sign-in, sessions and the login log."""
import csv
import os
import secrets
import threading
from datetime import datetime

import requests
from fastapi import HTTPException, Request
from google.auth import exceptions as google_exceptions
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from database import ensure_user

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_csv_lock = threading.Lock()


# The default in earlier versions of this public repository, so everyone knows it
_PUBLIC_SECRET = "moodify-secret-key-super-secure-12345"
_MIN_SECRET_LENGTH = 32


def load_session_secret() -> str:
    """Key that signs login cookies. Anyone who knows it can log in as anyone."""
    secret = os.getenv("SESSION_SECRET_KEY", "").strip()
    if not secret:
        problem = "is not set"
    elif secret == _PUBLIC_SECRET:
        problem = "is the old default, which is public"
    elif len(secret) < _MIN_SECRET_LENGTH:
        problem = f"is shorter than {_MIN_SECRET_LENGTH} characters"
    else:
        return secret
    print(f"[WARN] SESSION_SECRET_KEY {problem}. Using a random one instead, "
          "so everyone is signed out whenever the server restarts.")
    return secrets.token_urlsafe(48)


def verify_google_token(credential: str) -> dict:
    """Check signature, expiry, issuer and that the token was issued for this app."""
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    if not client_id:
        # Without it we cannot tell our tokens from another app's.
        raise HTTPException(status_code=503, detail="Google sign-in is not configured")
    try:
        claims = id_token.verify_oauth2_token(
            credential, google_requests.Request(), client_id, clock_skew_in_seconds=10
        )
    except google_exceptions.TransportError as e:
        print("[Auth Error] Could not reach Google:", e)
        raise HTTPException(status_code=503, detail="Could not reach Google. Please try again.")
    except (ValueError, google_exceptions.GoogleAuthError) as e:
        print("[Auth Error] Rejected Google token:", e)
        raise HTTPException(status_code=401, detail="Invalid Google token")

    if not claims.get("email") or not claims.get("email_verified"):
        raise HTTPException(status_code=401, detail="Google account has no verified email")
    return {
        "email": claims["email"],
        "name": claims.get("name") or claims["email"],
        "picture": claims.get("picture", ""),
    }


def require_auth(request: Request) -> dict:
    user = request.session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    # A cookie can outlive the database (e.g. a redeploy with a fresh disk).
    ensure_user(user["email"], user.get("name") or user["email"], user.get("picture", ""))
    return user


# ================= LOGIN LOG =================

def _csv_path() -> str:
    return os.getenv("LOGINS_CSV_PATH", os.path.join(BASE_DIR, "..", "user_logins.csv"))


def log_user_login(email: str, name: str):
    """Record a login locally and, if configured, in a Google Sheet.

    IP address and location are deliberately not collected. Their columns stay
    (blank) so existing files and sheets keep lining up.
    """
    login_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    path = _csv_path()
    try:
        with _csv_lock:
            is_new = not os.path.exists(path)
            with open(path, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                if is_new:
                    writer.writerow(["Name", "Email", "Login Time", "Location", "IP Address"])
                writer.writerow([name, email, login_time, "", ""])
    except OSError as e:
        print(f"[Login Log Error] Could not write CSV: {e}")

    webapp_url = os.getenv("GOOGLE_SHEET_WEBAPP_URL")
    if webapp_url:
        try:
            requests.post(webapp_url, timeout=5, json={
                "name": name, "email": email, "time": login_time, "location": "", "ip": "",
            }).raise_for_status()
        except requests.RequestException as e:
            print(f"[Google Sheets Sync Error] {type(e).__name__}")


def forget_logins(email: str):
    """Remove one user's rows from the local login log."""
    path = _csv_path()
    with _csv_lock:
        if not os.path.exists(path):
            return
        with open(path, newline="", encoding="utf-8") as f:
            rows = [r for r in csv.reader(f) if len(r) < 2 or r[1] != email]
        with open(path + ".tmp", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(rows)
        os.replace(path + ".tmp", path)
