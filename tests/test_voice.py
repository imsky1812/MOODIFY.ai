"""Spoken replies: natural voices, and a way through when one of them is down."""
import base64

import pytest

from fastapi.testclient import TestClient

import ai_voice
import main
from crisis import crisis_reply


@pytest.fixture
def service(monkeypatch):
    """Records each request. Voices in `down` fail, as happened with real ones."""
    log = {"asked": [], "down": set(), "text": None}

    async def save(text, voice, path):
        log["asked"].append(voice)
        log["text"] = text
        if voice in log["down"] or "all" in log["down"]:
            raise RuntimeError("The service closed the connection")
        with open(path, "wb") as f:
            f.write(b"audio")

    monkeypatch.setattr(ai_voice, "_save_audio", save)
    return log


@pytest.mark.parametrize("text, first_voice", [
    ("That sounds like a long day. Take a breath.", "en-IN-NeerjaExpressiveNeural"),
    ("Yaar, aaj ka din bahut lamba tha. Thoda aaram karo.", "en-IN-NeerjaExpressiveNeural"),
    ("आज का दिन बहुत लंबा था।", "hi-IN-SwaraNeural"),
])
def test_one_voice_for_english_and_hinglish_and_a_hindi_one_for_hindi(service, text, first_voice):
    assert base64.b64decode(ai_voice.synthesize_speech(text)) == b"audio"
    assert service["asked"] == [first_voice]


def test_a_voice_that_is_down_is_replaced_by_another(service):
    service["down"] = {"en-IN-NeerjaExpressiveNeural"}
    assert base64.b64decode(ai_voice.synthesize_speech("hello")) == b"audio"
    assert len(set(service["asked"])) == 2


def test_gives_up_after_two_tries_so_the_browser_voice_takes_over(service):
    service["down"] = {"all"}
    assert ai_voice.synthesize_speech("hello") == ""
    assert len(service["asked"]) == 2


@pytest.mark.parametrize("language", ["english", "hinglish", "hindi"])
def test_helpline_numbers_are_read_digit_by_digit(language):
    spoken = ai_voice.speakable(crisis_reply(language))
    assert "1, 4, 4, 1, 6" in spoken and "1, 1, 2" in spoken
    assert "14416" not in spoken


@pytest.mark.parametrize("language", ["english", "hinglish", "hindi"])
def test_crisis_replies_are_recorded_so_they_never_wait_for_the_service(service, language):
    # Changed the wording? Record it again: python backend/ai_voice.py
    service["down"] = {"all"}
    assert len(base64.b64decode(ai_voice.synthesize_speech(crisis_reply(language)))) > 50_000
    assert service["asked"] == []


def test_the_page_can_ask_for_speech(user, service):
    r = user.post("/api/speech", json={"text": "hello"})
    assert base64.b64decode(r.json()["audio_b64"]) == b"audio"


def test_speech_needs_a_login_and_a_reasonable_length(user, service):
    assert TestClient(main.app).post("/api/speech", json={"text": "hi"}).status_code == 401
    assert user.post("/api/speech", json={"text": "x" * 5000}).status_code == 422


def test_symbols_are_not_read_aloud_but_words_and_ordinary_numbers_stay(service):
    ai_voice.synthesize_speech("**Breathe** 🌙 for 10 minutes — it's 2026, you're okay ✨")
    assert service["text"] == "Breathe for 10 minutes, it's 2026, you're okay"
