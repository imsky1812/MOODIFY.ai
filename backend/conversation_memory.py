"""
MOODIFY.ai — Conversation Memory Manager

SQLite is the source of truth. This module keeps a per-user copy of recent
messages and the latest score in RAM for fast LLM context, loading it from
the database the first time a user is seen after a restart.
"""

from collections import deque
import threading

from database import (
    get_chat_history,
    get_latest_wellbeing_score,
    save_chat_message,
)

# Messages kept in RAM per user (the LLM only sees the last few)
MAX_HISTORY = 50

_lock = threading.RLock()
_states = {}


class _State:
    def __init__(self, user_email):
        rows = get_chat_history(user_email, limit=MAX_HISTORY)
        self.messages = deque(
            ({"role": r["role"], "content": r["text"]} for r in rows), maxlen=MAX_HISTORY
        )
        self.score = get_latest_wellbeing_score(user_email)


def _state(user_email) -> _State:
    with _lock:
        if user_email not in _states:
            _states[user_email] = _State(user_email)
        return _states[user_email]


def _add(user_email, role, text, score=None, emotion=None, risk=None):
    with _lock:
        # Load first: loading after the save would pick this message up twice.
        state = _state(user_email)
        save_chat_message(user_email, role, text, score, emotion, risk)
        state.messages.append({"role": role, "content": text})


def add_user_message(text, user_email, wellbeing_score=None, detected_emotion=None, risk_level=None):
    _add(user_email, "user", text, wellbeing_score, detected_emotion, risk_level)


def add_assistant_message(text, user_email):
    _add(user_email, "assistant", text)


def get_history(user_email):
    """Recent messages, oldest first, in the LLM API's format."""
    with _lock:
        return list(_state(user_email).messages)


def set_score(score, user_email):
    with _lock:
        _state(user_email).score = score


def get_score(user_email):
    """Latest wellbeing score, or None if the user has none yet."""
    with _lock:
        return _state(user_email).score


def clear_memory(user_email):
    """Drop the RAM copy. It reloads from the database on next use."""
    with _lock:
        _states.pop(user_email, None)
