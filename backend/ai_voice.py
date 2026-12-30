"""Turns replies into natural speech with Microsoft's free Edge voices."""
import asyncio
import base64
import hashlib
import os
import re
import tempfile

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
TIMEOUT = 8  # seconds per voice; someone is waiting for an answer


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


async def _save_audio(text, voice, path):
    await asyncio.wait_for(edge_tts.Communicate(text, voice).save(path), TIMEOUT)


def synthesize_speech(text: str) -> str:
    """Return MP3 speech as base64, or "" so the browser uses its own voice."""
    if os.path.exists(_recording_path(text)):
        with open(_recording_path(text), encoding="ascii") as f:
            return f.read()
    spoken = speakable(text)
    if not spoken:
        return ""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "reply.mp3")
        for voice in VOICES["devanagari" if contains_devanagari(text) else "latin"]:
            try:
                asyncio.run(_save_audio(spoken, voice, path))
                with open(path, "rb") as f:
                    return base64.b64encode(f.read()).decode("ascii")
            except Exception as e:
                print(f"TTS error ({voice}): {type(e).__name__} {e}")
    return ""


def record_crisis_replies():
    """Run after changing the wording in crisis.py: python backend/ai_voice.py"""
    from crisis import _REPLIES

    global TIMEOUT
    TIMEOUT = 60
    os.makedirs(RECORDINGS, exist_ok=True)
    for name in os.listdir(RECORDINGS):
        os.remove(os.path.join(RECORDINGS, name))
    for language, text in _REPLIES.items():
        audio = synthesize_speech(text)
        if not audio:
            raise SystemExit(f"Could not record the {language} reply. Try again.")
        with open(_recording_path(text), "w", encoding="ascii") as f:
            f.write(audio)
        print("Recorded", language)


if __name__ == "__main__":
    record_crisis_replies()
