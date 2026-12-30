"""Spotify access. Every user connects, and only ever uses, their own account."""
import os

import requests
import spotipy
from dotenv import load_dotenv
from spotipy.cache_handler import CacheHandler
from spotipy.oauth2 import SpotifyOAuth, SpotifyOauthError

from database import delete_spotify_token, get_spotify_token, save_spotify_token

load_dotenv()

SCOPE = (
    "user-read-playback-state "
    "user-modify-playback-state "
    "user-read-currently-playing "
    "streaming"
)

# Spotify closed its recommendations endpoint to new apps, so moods map to searches.
MOOD_QUERIES = {
    "sad": "sad acoustic",
    "calm": "calm ambient chill",
    "happy": "happy upbeat pop",
    "neutral": "indie lofi",
}


class _UserTokenStore(CacheHandler):
    def __init__(self, user_email):
        self.user_email = user_email

    def get_cached_token(self):
        return get_spotify_token(self.user_email)

    def save_token_to_cache(self, token_info):
        save_spotify_token(self.user_email, token_info)


def _setting(name):
    # Both spellings are in use: SPOTIFY_* in the docs, SPOTIPY_* is the library's own.
    return os.getenv(f"SPOTIFY_{name}") or os.getenv(f"SPOTIPY_{name}")


def _oauth(user_email, state=None) -> SpotifyOAuth:
    return SpotifyOAuth(
        client_id=_setting("CLIENT_ID"),
        client_secret=_setting("CLIENT_SECRET"),
        redirect_uri=_setting("REDIRECT_URI"),
        scope=SCOPE,
        state=state,
        cache_handler=_UserTokenStore(user_email),
        open_browser=False,
        requests_timeout=10,
    )


def get_authorize_url(user_email, state):
    return _oauth(user_email, state).get_authorize_url()


def connect(user_email, code):
    """Exchange the code from Spotify's callback and store this user's token."""
    _oauth(user_email).get_access_token(code, check_cache=False)


def get_valid_token(user_email):
    """This user's access token, refreshed if needed, or None if not connected."""
    if not get_spotify_token(user_email):
        return None
    try:
        oauth = _oauth(user_email)
        token = oauth.validate_token(oauth.cache_handler.get_cached_token())
    except SpotifyOauthError as e:
        print("[Spotify] Could not refresh token:", e)
        if e.error == "invalid_grant":  # the user revoked access
            delete_spotify_token(user_email)
        return None
    except requests.RequestException as e:
        print("[Spotify] Could not reach Spotify:", type(e).__name__)
        return None
    return token["access_token"] if token else None


def search_track(user_email, query):
    token = get_valid_token(user_email)
    if not token:
        return []
    try:
        results = spotipy.Spotify(auth=token, requests_timeout=10).search(q=query, limit=5, type="track")
    except (spotipy.SpotifyException, requests.RequestException) as e:
        print("[Spotify] Search failed:", e)
        return []
    return [
        {
            "name": t["name"],
            "artist": t["artists"][0]["name"],
            "uri": t["uri"],
            "image": t["album"]["images"][0]["url"] if t["album"]["images"] else None,
        }
        for t in results["tracks"]["items"] if t
    ]


def get_recommendations_by_mood(user_email, mood):
    return search_track(user_email, MOOD_QUERIES.get(mood.strip().lower(), MOOD_QUERIES["neutral"]))
