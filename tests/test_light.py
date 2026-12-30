"""The drifting light takes its colours from how someone feels."""
import json
import os
import shutil
import subprocess

import pytest
from conftest import ROOT

import main

NODE = shutil.which("node")

# Just enough of a browser to load the file, and no graphics at all
BROWSER = """
const page = new Set();
globalThis.matchMedia = () => ({ matches: false });
globalThis.document = { getElementById: () => null, documentElement: { classList: page } };
globalThis.innerWidth = 800; globalThis.innerHeight = 600;
"""


def run(expression):
    with open(os.path.join(ROOT, "frontend", "light.js"), encoding="utf-8") as f:
        code = f"{BROWSER}\n{f.read()}\nconsole.log(JSON.stringify({expression}))"
    result = subprocess.run([NODE, "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_a_reply_says_which_emotion_was_noticed(user, groq):
    groq.reply(reply="Go on.", wellbeing_score=30, command="none", music_query=None,
               risk_level="LOW", emotion="sadness")
    data = user.post("/analyze-text/", json={"text": "aaj mann bahut bhaari hai yaar"}).json()
    assert data["emotion"] == "sadness"


def test_a_spoken_message_does_too(user, groq, monkeypatch):
    monkeypatch.setattr(main, "transcribe_audio", lambda audio: "aaj mann bahut bhaari hai yaar")
    monkeypatch.setattr(main, "start_speech", lambda *a: "id")
    groq.reply(reply="Go on.", wellbeing_score=30, command="none", music_query=None,
               risk_level="LOW", emotion="fear")
    data = user.post("/analyze-audio/", files={"audio": ("v.webm", b"x", "audio/webm")}).json()
    assert data["emotion"] == "fear"


@pytest.mark.skipif(not NODE, reason="needs Node")
@pytest.mark.parametrize("emotion, score, risk, mood", [
    ("sadness", 55, "LOW", "heavy"),
    ("fear", 55, "LOW", "anxious"),
    ("anger", 55, "LOW", "restless"),
    ("disgust", 55, "LOW", "restless"),
    ("joy", 55, "LOW", "hopeful"),
    # nothing clear in the words: go by the score
    ("neutral", 20, "LOW", "heavy"),
    ("neutral", 55, "LOW", "steady"),
    (None, 85, "LOW", "hopeful"),
    ("surprise", None, "UNKNOWN", None),
    # a crisis never gets alarming colours
    ("anger", 10, "HIGH", "steady"),
])
def test_the_light_follows_the_feeling(emotion, score, risk, mood):
    assert run(f"moodFor({json.dumps(emotion)}, {json.dumps(score)}, {json.dumps(risk)})") == mood


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_without_graphics_the_page_still_works_on_a_plain_colour():
    assert run("(Light.feel('steady'), Light.push(1, 1), Light.orb(0.5), Light.calm(true), "
               "[Light.mood, page.has('no-light')])") == ["steady", True]
