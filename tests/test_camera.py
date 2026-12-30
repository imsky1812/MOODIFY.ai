import base64

import cv2
import numpy as np
import pytest
from conftest import FACE

import camera_stream
from mental_state import calculate_stress_score

FRAME = "data:image/jpeg;base64," + base64.b64encode(
    cv2.imencode(".jpg", np.zeros((40, 40, 3), np.uint8))[1]).decode()


@pytest.fixture(autouse=True)
def no_throttle(monkeypatch):
    monkeypatch.setattr(camera_stream, "MIN_INTERVAL", 0, raising=False)


def frame(client):
    return client.post("/analyze-frame/", json={"image": FRAME}).json()


@pytest.mark.parametrize("face", ["sad", "angry", "fear", "disgust"])
def test_unhappy_faces_score_below_happy_ones(face):
    assert calculate_stress_score("neutral", face)[0] < calculate_stress_score("neutral", "neutral")[0]
    assert calculate_stress_score("neutral", face)[1] != "Healthy"


def test_new_emotion_updates_score_and_message(user):
    data = frame(user)
    assert data["emotion"] == "sad" and data["wellbeing"] == 45 and data["message"] == "Go on."


def test_same_emotion_does_not_call_the_llm_again(user, groq):
    frame(user)
    frame(user)
    assert len(groq.calls) == 1


def test_camera_state_is_private_to_each_user(user, login):
    frame(user)
    assert login("b@example.test").get("/camera-state").json()["emotion"] == "Detecting..."


def test_frame_without_a_face_reports_no_emotion(user):
    FACE["confidence"] = 0
    data = frame(user)
    assert data["emotion"] == "Detecting..." and data["region"] is None


def test_recent_face_emotion_reaches_the_chat(user, groq):
    frame(user)
    user.post("/analyze-text/", json={"text": "hello"})
    assert "face" in groq.calls[-1][0]["content"].split("SIGNALS")[-1].lower()
