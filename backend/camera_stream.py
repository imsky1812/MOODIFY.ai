"""Facial emotion from webcam frames, tracked separately for each user."""
import base64
import threading
import time
from collections import deque

import cv2
import numpy as np

EMOTION_SMOOTHING = 5
MIN_INTERVAL = 0.5  # seconds between analyses per user, to save CPU
DETECTING = "Detecting..."

_lock = threading.Lock()
_states = {}


class _State:
    def __init__(self):
        self.recent = deque(maxlen=EMOTION_SMOOTHING)
        self.emotion = DETECTING
        self.wellbeing = "--"
        self.risk = "--"
        self.message = "Detecting your emotion..."
        self.region = None
        self.last_analysis = 0.0
        self.last_face = 0.0


def _state(user_email) -> _State:
    with _lock:
        return _states.setdefault(user_email, _State())


def get_state(user_email):
    s = _state(user_email)
    return {
        "emotion": s.emotion,
        "wellbeing": s.wellbeing,
        "risk": s.risk,
        "message": s.message,
        "region": s.region,
    }


def update_state(user_email, score, risk, message):
    s = _state(user_email)
    s.wellbeing, s.risk = score, risk
    if message:
        s.message = message


def recent_emotion(user_email, max_age=60):
    """The user's facial emotion, if a face was seen in the last `max_age` seconds."""
    s = _state(user_email)
    return s.emotion if s.last_face and time.time() - s.last_face <= max_age else None


def clear_state(user_email):
    with _lock:
        _states.pop(user_email, None)


def _decode(b64_string):
    encoded = b64_string.split(",", 1)[-1]
    return cv2.imdecode(np.frombuffer(base64.b64decode(encoded), np.uint8), cv2.IMREAD_COLOR)


def analyze_base64_frame(user_email, b64_string):
    """Analyze one frame. Returns the new emotion if it changed, otherwise None."""
    s = _state(user_email)
    now = time.time()
    if now - s.last_analysis < MIN_INTERVAL:
        return None
    s.last_analysis = now

    try:
        frame = _decode(b64_string)
        if frame is None:
            s.region = None
            return None

        from deepface import DeepFace  # slow import, only when the camera is used
        result = DeepFace.analyze(
            frame, actions=["emotion"], enforce_detection=False, silent=True
        )[0]
    except Exception as e:
        print(f"[Camera Warning] Frame analysis failed: {e}")
        s.region = None
        return None

    # With enforce_detection off, DeepFace still "finds" an emotion in an empty
    # room, but reports zero confidence that there was a face.
    if result.get("face_confidence", 1) == 0:
        s.region = None
        return None

    s.region = result.get("region")
    s.last_face = now
    s.recent.append(result["dominant_emotion"])
    emotion = max(set(s.recent), key=s.recent.count)
    if emotion == s.emotion:
        return None
    s.emotion = emotion
    return emotion
