import base64
import csv
import json
import os

import pytest
import requests
from conftest import google_token
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner

import main


def attempt(credential):
    return TestClient(main.app).post("/api/auth/google", json={"credential": credential}).status_code


def test_valid_google_token_logs_in(user):
    assert user.get("/api/auth/status").json()["user"]["email"] == "a@example.test"


@pytest.fixture
def lenient_google(monkeypatch):
    """Google's tokeninfo answers 200 for any app's token; the app must check more."""
    class Reply:
        status_code, text = 200, ""
        json = staticmethod(lambda: {"email": "victim@example.test", "name": "v", "aud": "other"})
    monkeypatch.setattr(requests, "get", lambda *a, **k: Reply())
    monkeypatch.setattr(requests, "post", lambda *a, **k: Reply())


@pytest.mark.parametrize("credential", [
    "mock_guest_token",
    google_token(aud="some-other-app"),
    google_token(iss="https://evil.example"),
    google_token(exp=1000, iat=900),
    google_token(email_verified=False),
], ids=["hardcoded", "other-app", "wrong-issuer", "expired", "unverified-email"])
def test_untrusted_credentials_are_rejected(credential, lenient_google):
    assert attempt(credential) in (400, 401)


def test_login_is_refused_when_client_id_is_not_configured(monkeypatch, lenient_google):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")
    assert attempt(google_token(aud="anything")) == 503


def test_missing_session_secret_never_falls_back_to_a_known_value(monkeypatch):
    monkeypatch.delenv("SESSION_SECRET_KEY")
    first, second = main.load_session_secret(), main.load_session_secret()
    assert first != second and len(first) >= 32


@pytest.mark.parametrize("bad", ["moodify-secret-key-super-secure-12345",
                                 " moodify-secret-key-super-secure-12345\n", "short"])
def test_public_or_weak_session_secret_is_refused_even_if_configured(monkeypatch, bad):
    # The live site had the old default from the public code in its settings
    monkeypatch.setenv("SESSION_SECRET_KEY", bad)
    secret = main.load_session_secret()
    assert secret.strip() != bad.strip() and len(secret) >= 32


def test_cookie_signed_with_the_old_public_secret_is_rejected():
    payload = base64.b64encode(json.dumps({"user": {"email": "x@example.test"}}).encode())
    cookie = TimestampSigner("moodify-secret-key-super-secure-12345").sign(payload).decode()
    client = TestClient(main.app, cookies={"session": cookie})
    assert client.get("/api/auth/status").json()["logged_in"] is False


def test_login_log_holds_no_ip_or_location(user):
    with open(os.environ["LOGINS_CSV_PATH"], encoding="utf-8") as f:
        row = list(csv.DictReader(f))[0]
    assert row["Email"] == "a@example.test"
    assert row["IP Address"] == "" and row["Location"] == ""


def test_session_survives_a_wiped_database(user):
    import database
    database.get_connection().execute("DELETE FROM users")
    database.get_connection().commit()
    user.post("/analyze-text/", json={"text": "hello"})
    assert len(user.get("/api/history").json()["history"]) == 2


def test_delete_account_removes_only_that_users_data(user, login):
    other = login("b@example.test")
    for client in (user, other):
        client.post("/analyze-text/", json={"text": "hello"})
        client.post("/api/community/posts", json={"content": "hi"})
    assert user.delete("/api/account").status_code == 200
    assert user.get("/api/auth/status").json()["logged_in"] is False
    assert login("a@example.test").get("/api/history").json()["history"] == []
    assert len(other.get("/api/history").json()["history"]) == 2
    assert len(other.get("/api/community/posts").json()["posts"]) == 1


def test_delete_account_scrubs_the_login_log(user, login):
    login("b@example.test")
    user.delete("/api/account")
    with open(os.environ["LOGINS_CSV_PATH"], encoding="utf-8") as f:
        assert [r["Email"] for r in csv.DictReader(f)] == ["b@example.test"]


def test_privacy_page_is_public():
    assert TestClient(main.app).get("/privacy").status_code == 200


def test_community_post_size_and_tag_are_limited(user):
    post = lambda **body: user.post("/api/community/posts", json=body).status_code
    assert post(content="A" * 5000) == 422
    assert post(content="ok", mood_tag="<img src=x>") == 422
    assert post(content="ok", mood_tag="happy") == 200
