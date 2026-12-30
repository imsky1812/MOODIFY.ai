"""Spoken replies: natural voices, an early start, and a way through when one is down."""
import threading
import time

import pytest

import ai_voice
import main
from crisis import crisis_reply


@pytest.fixture
def service(monkeypatch):
    """Records each request. Voices in `down` fail, as happened with real ones."""
    log = {"asked": [], "down": set(), "text": None}

    def stream(text, voice):
        log["asked"].append(voice)
        log["text"] = text
        if voice in log["down"] or "all" in log["down"]:
            raise RuntimeError("The service closed the connection")
        yield b"first "
        yield b"second"

    monkeypatch.setattr(ai_voice, "_stream", stream)
    return log


def spoken(text):
    return b"".join(ai_voice.speech_chunks(text))


@pytest.mark.parametrize("text, first_voice", [
    ("That sounds like a long day. Take a breath.", "en-IN-NeerjaExpressiveNeural"),
    ("Yaar, aaj ka din bahut lamba tha. Thoda aaram karo.", "en-IN-NeerjaExpressiveNeural"),
    ("आज का दिन बहुत लंबा था।", "hi-IN-SwaraNeural"),
])
def test_one_voice_for_english_and_hinglish_and_a_hindi_one_for_hindi(service, text, first_voice):
    assert spoken(text) == b"first second"
    assert service["asked"] == [first_voice]


def test_a_voice_that_is_down_is_replaced_by_another(service):
    service["down"] = {"en-IN-NeerjaExpressiveNeural"}
    assert spoken("hello") == b"first second"
    assert len(set(service["asked"])) == 2


def test_gives_up_after_two_tries_so_the_browser_voice_takes_over(service):
    service["down"] = {"all"}
    assert spoken("hello") == b""
    assert len(service["asked"]) == 2


def test_a_voice_that_breaks_off_is_not_followed_by_a_second_voice_starting_over(monkeypatch):
    asked = []

    def breaks(text, voice):
        asked.append(voice)
        yield b"half"
        raise RuntimeError("dropped")
    monkeypatch.setattr(ai_voice, "_stream", breaks)
    assert spoken("hello") == b"half" and len(asked) == 1


@pytest.mark.parametrize("language", ["english", "hinglish", "hindi"])
def test_helpline_numbers_are_read_digit_by_digit(language):
    said = ai_voice.speakable(crisis_reply(language))
    assert "1, 4, 4, 1, 6" in said and "1, 1, 2" in said
    assert "14416" not in said


@pytest.mark.parametrize("language", ["english", "hinglish", "hindi"])
def test_crisis_replies_are_recorded_so_they_never_wait_for_the_service(service, language):
    # Changed the wording? Record it again: python backend/ai_voice.py
    service["down"] = {"all"}
    assert len(spoken(crisis_reply(language))) > 50_000
    assert service["asked"] == []


def test_symbols_are_not_read_aloud_but_words_and_ordinary_numbers_stay(service):
    spoken("**Breathe** 🌙 for 10 minutes — it's 2026, you're okay ✨")
    assert service["text"] == "Breathe for 10 minutes, it's 2026, you're okay"


# ---------- playing it while it is being made ----------

def talk(client, monkeypatch, transcript="hello there"):
    monkeypatch.setattr(main, "transcribe_audio", lambda data: transcript)
    return client.post("/analyze-audio/", files={"audio": ("v.webm", b"x", "audio/webm")}).json()


def test_the_reply_comes_with_an_address_for_its_speech(user, service, monkeypatch):
    url = talk(user, monkeypatch)["speech_url"]
    for _ in range(2):  # a browser may ask again, for example after a dropped connection
        r = user.get(url)
        assert r.content == b"first second" and r.headers["content-type"] == "audio/mpeg"


def test_the_reply_and_the_first_words_do_not_wait_for_the_rest(user, monkeypatch):
    finish = threading.Event()

    def slow(text, voice):
        yield b"first "
        finish.wait(5)
        yield b"second"
    monkeypatch.setattr(ai_voice, "_stream", slow)
    start = time.perf_counter()
    talk(user, monkeypatch)
    speech = next(iter(ai_voice._speeches.values()))
    assert next(speech.chunks()) == b"first " and time.perf_counter() - start < 3
    finish.set()
    assert b"".join(speech.chunks()) == b"first second"


def test_failed_speech_is_an_error_so_the_page_uses_the_browser_voice(user, service, monkeypatch):
    service["down"] = {"all"}
    assert user.get(talk(user, monkeypatch)["speech_url"]).status_code == 503


def test_nobody_else_can_listen_to_a_reply(user, login, service, monkeypatch):
    url = talk(user, monkeypatch)["speech_url"]
    assert login("b@example.test").get(url).status_code == 404
    user.cookies.clear()
    assert user.get(url).status_code == 401


def test_old_speech_is_forgotten(user, service, monkeypatch):
    url = talk(user, monkeypatch)["speech_url"]
    monkeypatch.setattr(ai_voice, "KEEP_SECONDS", -1)
    talk(user, monkeypatch)
    assert user.get(url).status_code == 404
