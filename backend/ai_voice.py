"""Turns replies into natural speech with Microsoft's free Edge voices."""
import base64
import hashlib
import os
import re
import secrets
import threading
import time

import edge_tts

from llm_response import contains_devanagari

# First choice, then a backup, because one voice can be down while others work.
# English and Hinglish share a voice, so the companion never turns into someone
# else mid-chat. The "Multilingual" voices (Ava, Andrew, Emma) are good too, but
# took up to 30 seconds. List them all with: edge-tts --list-voices
VOICES = {
    "latin": ("en-IN-NeerjaExpressiveNeural", "en-US-AvaNeural"),
    "devanagari": ("hi-IN-SwaraNeural", "en-US-EmmaMultilingualNeural"),
}
TIMEOUT = 6  # seconds without a sign of life before trying the other voice
KEEP_SECONDS = 180  # how long a reply can be fetched


# Crisis replies are recorded in advance, so they play at once even when the
# service is down. File names come from the wording, so an edited reply can never
# play an old recording.
RECORDINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "speech")


def _recording_path(text):
    return os.path.join(RECORDINGS, hashlib.sha256(text.encode("utf-8")).hexdigest()[:16] + ".txt")


def speakable(text: str) -> str:
    """The reply as it should be said, rather than as it is written."""
    # Helplines: "1, 4, 4, 1, 6", not "fourteen thousand four hundred sixteen"
    text = re.sub(r"\b(14416|112)\b", lambda m: ", ".join(m[0]), text)
    text = re.sub(r"\s*[—–]\s*", ", ", text)
    text = re.sub(r"[*_#`~]", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2190-\u2BFF\uFE0F\u200D]", "", text)  # emoji
    return re.sub(r"\s+", " ", text).strip()


def _stream(text, voice):
    """MP3 pieces, as the service makes them."""
    communicate = edge_tts.Communicate(
        text, voice, connect_timeout=TIMEOUT, receive_timeout=TIMEOUT, max_retries=0)
    for item in communicate.stream_sync():
        if item["type"] == "audio":
            yield item["data"]


def speech_chunks(text: str):
    """Yield MP3 speech. Yields nothing if no voice works."""
    if os.path.exists(_recording_path(text)):
        with open(_recording_path(text), encoding="ascii") as f:
            yield base64.b64decode(f.read())
        return
    spoken = speakable(text)
    if not spoken:
        return
    started = False
    for voice in VOICES["devanagari" if contains_devanagari(text) else "latin"]:
        try:
            for chunk in _stream(spoken, voice):
                started = True
                yield chunk
            if started:
                return
        except Exception as e:
            print(f"TTS error ({voice}): {type(e).__name__} {e}")
            if started:
                return  # better cut short than a second voice starting over


# ================= PLAYING WHILE IT IS BEING MADE =================

class _Speech:
    """Speech made in the background, readable from the start at any time."""

    def __init__(self, text, owner):
        self.owner, self.created = owner, time.monotonic()
        self._made, self._done, self._news = [], False, threading.Condition()
        threading.Thread(target=self._make, args=(text,), daemon=True).start()

    def _make(self, text):
        try:
            for chunk in speech_chunks(text):
                with self._news:
                    self._made.append(chunk)
                    self._news.notify_all()
        finally:
            with self._news:
                self._done = True
                self._news.notify_all()

    def chunks(self):
        i = 0
        while True:
            with self._news:
                self._news.wait_for(lambda: self._done or len(self._made) > i)
                if len(self._made) <= i:
                    return
                chunk = self._made[i]
            i += 1
            yield chunk


_speeches = {}
_speeches_lock = threading.Lock()


def start_speech(text: str, owner: str) -> str:
    """Begin making speech at once and return the id to fetch it with."""
    speech_id = secrets.token_urlsafe(16)
    with _speeches_lock:
        for old in [k for k, v in _speeches.items() if time.monotonic() - v.created > KEEP_SECONDS]:
            del _speeches[old]
        _speeches[speech_id] = _Speech(text, owner)
    return speech_id


def get_speech(speech_id: str, owner: str):
    speech = _speeches.get(speech_id)
    return speech if speech and speech.owner == owner else None


def record_crisis_replies():
    """Run after changing the wording in crisis.py: python backend/ai_voice.py"""
    from crisis import _REPLIES

    global TIMEOUT
    TIMEOUT = 60
    os.makedirs(RECORDINGS, exist_ok=True)
    for name in os.listdir(RECORDINGS):
        os.remove(os.path.join(RECORDINGS, name))
    for language, text in _REPLIES.items():
        audio = b"".join(speech_chunks(text))
        if not audio:
            raise SystemExit(f"Could not record the {language} reply. Try again.")
        with open(_recording_path(text), "w", encoding="ascii") as f:
            f.write(base64.b64encode(audio).decode("ascii"))
        print("Recorded", language)


if __name__ == "__main__":
    record_crisis_replies()
