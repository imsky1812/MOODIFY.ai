import time
from urllib.parse import parse_qs, urlparse

import pytest
import spotipy
from spotipy.oauth2 import SpotifyOAuth, SpotifyOauthError

SCOPE = "user-read-playback-state user-modify-playback-state user-read-currently-playing streaming"


@pytest.fixture(autouse=True)
def fake_spotify(monkeypatch):
    def exchange(self, payload):
        raise AssertionError("unexpected network call")

    def get_access_token(self, code=None, as_dict=True, check_cache=True):
        token = {"access_token": f"token-{code}", "refresh_token": "r", "scope": SCOPE,
                 "expires_at": int(time.time()) + 3600, "expires_in": 3600}
        self.cache_handler.save_token_to_cache(token)
        return token
    monkeypatch.setattr(SpotifyOAuth, "get_access_token", get_access_token)


def connect(client, code):
    login = client.get("/spotify-login", follow_redirects=False)
    state = parse_qs(urlparse(login.headers["location"]).query).get("state", [""])[0]
    return client.get("/callback", params={"code": code, "state": state}, follow_redirects=False)


def test_each_user_gets_only_their_own_token(user, login):
    other = login("b@example.test")
    connect(user, "A")
    assert user.get("/spotify-token").json().get("token") == "token-A"
    assert "token" not in other.get("/spotify-token").json()


def test_callback_with_wrong_state_is_rejected(user):
    user.get("/spotify-login", follow_redirects=False)
    user.get("/callback", params={"code": "evil", "state": "wrong"}, follow_redirects=False)
    assert "token" not in user.get("/spotify-token").json()


def test_revoked_access_asks_the_user_to_reconnect(user, monkeypatch):
    connect(user, "A")
    def refused(self, refresh_token):
        raise SpotifyOauthError("invalid_grant", error="invalid_grant")
    monkeypatch.setattr(SpotifyOAuth, "refresh_access_token", refused)
    monkeypatch.setattr(SpotifyOAuth, "is_token_expired", staticmethod(lambda t: True))
    response = user.get("/spotify-token")
    assert response.status_code == 200 and "token" not in response.json()


def test_mood_music_uses_search_and_tolerates_missing_artwork(user, monkeypatch):
    connect(user, "A")
    track = {"name": "n", "artists": [{"name": "a"}], "uri": "u", "album": {"images": []}}
    monkeypatch.setattr(spotipy.Spotify, "search", lambda self, **k: {"tracks": {"items": [track]}})
    monkeypatch.setattr(spotipy.Spotify, "recommendations", lambda self, **k: 1 / 0)
    assert user.get("/spotify-recommend", params={"mood": "sad"}).json() == [
        {"name": "n", "artist": "a", "uri": "u", "image": None}]
