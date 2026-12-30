"""Test setup: real app and real SQLite, with only the outside world stubbed.

Heavy ML packages and every network service are replaced here, so the suite
runs in seconds and can never touch real accounts, quotas or data.
"""
import os
import sys
import tempfile
import time
import types

_TMP = tempfile.mkdtemp(prefix="moodify-tests-")
# Set before importing the app: load_dotenv() never overrides existing values.
os.environ.update(
    GROQ_API_KEY="test",
    GOOGLE_CLIENT_ID="moodify-client-id",
    GOOGLE_SHEET_WEBAPP_URL="",
    SPOTIFY_CLIENT_ID="spotify-id",
    SPOTIFY_CLIENT_SECRET="spotify-secret",
    SPOTIFY_REDIRECT_URI="http://127.0.0.1:8000/callback",
    SESSION_SECRET_KEY="test-only-session-secret-0123456789abcdef",
    COOKIE_SECURE="",
    BACKUP_DIR="",
    DATABASE_PATH=os.path.join(_TMP, "test.db"),
    LOGINS_CSV_PATH=os.path.join(_TMP, "logins.csv"),
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

_text_emotion = types.ModuleType("text_emotion")
_text_emotion.detect_text_emotion = lambda text: "sadness"
_text_emotion.preload_text_model = lambda: None
sys.modules["text_emotion"] = _text_emotion

_ffmpeg = types.ModuleType("static_ffmpeg")
_ffmpeg.run = types.SimpleNamespace(
    get_or_fetch_platform_executables_else_raise=lambda: ("ffmpeg", "ffprobe")
)
sys.modules["static_ffmpeg"] = _ffmpeg

FACE = {"emotion": "sad", "confidence": 0.9}
_deepface = types.ModuleType("deepface")
_deepface.DeepFace = types.SimpleNamespace(
    analyze=lambda *a, **k: [{
        "dominant_emotion": FACE["emotion"],
        "face_confidence": FACE["confidence"],
        "region": {"x": 1, "y": 1, "w": 9, "h": 9},
    }]
)
sys.modules["deepface"] = _deepface

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from google.auth import crypt, jwt
from google.oauth2 import id_token

import camera_stream
import conversation_memory
import database
import llm_response
import main

_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PRIVATE = _key.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.TraditionalOpenSSL,
    serialization.NoEncryption(),
)
_PUBLIC = _key.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
)


def google_token(email="a@example.test", **overrides):
    """A properly signed Google-style ID token."""
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com", "aud": "moodify-client-id",
        "iat": now - 5, "exp": now + 600, "sub": email, "email": email,
        "email_verified": True, "name": "Test User", **overrides,
    }
    return jwt.encode(crypt.RSASigner.from_string(_PRIVATE, "kid1"), claims).decode()


class FakeGroq:
    """Stands in for the Groq client and records what the app sends to it."""

    def __init__(self):
        self.calls, self.content, self.error = [], None, None
        self.reply(reply="Go on.", wellbeing_score=60, command="none",
                   music_query=None, risk_level="LOW", emotion="neutral")
        self.chat = types.SimpleNamespace(completions=self)

    def reply(self, **fields):
        import json
        self.content = json.dumps(fields)

    def create(self, **kwargs):
        self.calls.append(kwargs["messages"])
        self.model = kwargs["model"]
        if self.error:
            raise self.error
        message = types.SimpleNamespace(content=self.content)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    monkeypatch.setattr(id_token, "_fetch_certs", lambda *a, **k: {"kid1": _PUBLIC})
    database.init_db()
    conn = database.get_connection()
    for table in ("community_posts", "chat_history", "sessions", "spotify_tokens", "users"):
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone():
            conn.execute(f"DELETE FROM {table}")
    conn.commit()
    if os.path.exists(os.environ["LOGINS_CSV_PATH"]):
        os.remove(os.environ["LOGINS_CSV_PATH"])
    FACE.update(emotion="sad", confidence=0.9)
    forget_everything_in_ram()


def forget_everything_in_ram():
    """What a server restart does: RAM is gone, SQLite is not."""
    for module, names in ((conversation_memory, ("_states", "_user_histories", "_user_scores")),
                          (camera_stream, ("_states", "emotion_history"))):
        for name in names:
            if hasattr(module, name):
                getattr(module, name).clear()


@pytest.fixture
def groq(monkeypatch):
    fake = FakeGroq()
    monkeypatch.setattr(llm_response, "client", fake)
    return fake


@pytest.fixture
def login():
    def _login(email="a@example.test"):
        client = TestClient(main.app)
        response = client.post("/api/auth/google", json={"credential": google_token(email)})
        assert response.status_code == 200, response.text
        return client
    return _login


@pytest.fixture
def user(login, groq):
    return login()
