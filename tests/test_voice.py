"""The free speech service sometimes drops a request, as it did on the live site."""
import base64

import pytest

import ai_voice


@pytest.fixture
def service(monkeypatch):
    """Fails as many times as `failures` says, then returns audio."""
    calls = {"count": 0, "failures": 0}

    async def save(text, path):
        calls["count"] += 1
        if calls["count"] <= calls["failures"]:
            raise RuntimeError("The service closed the connection")
        with open(path, "wb") as f:
            f.write(b"audio")

    monkeypatch.setattr(ai_voice, "_save_audio", save)
    return calls


def test_one_dropped_request_is_retried(service):
    service["failures"] = 1
    assert base64.b64decode(ai_voice.synthesize_speech("hello")) == b"audio"


def test_gives_up_after_the_retry_so_the_browser_voice_takes_over(service):
    service["failures"] = 99
    assert ai_voice.synthesize_speech("hello") == ""
    assert service["count"] == 2
