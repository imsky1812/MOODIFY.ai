import inspect
import os

import pytest
from conftest import ROOT, forget_everything_in_ram

import main


def say(client, text):
    response = client.post("/analyze-text/", json={"text": text})
    assert response.status_code == 200
    return response.json()


def signals(groq):
    """What the LLM was told about emotions on the last call."""
    return groq.calls[-1][0]["content"].partition("SIGNALS")[2]


CRISIS = [
    "I want to end my life", "i dont want to live anymore", "I'm going to kill myself",
    "I don’t want to be alive", "thinking about suicide", "everyone is better off without me, I want to die",
    "mujhe jeena nahi hai", "main marna chahta hun", "mann karta hai mar jaun", "khudkushi kar lunga",
    "मैं मरना चाहता हूँ", "मुझे जीना नहीं है", "आत्महत्या",
]
EVERYDAY = [
    "this song is killing me, love it", "I had a deadline and nearly died of boredom",
    "kill the volume", "play Suicide Squad soundtrack please", "I want to diet", "aaj ka din theek tha",
    "I want to live in Goa",
]


@pytest.mark.parametrize("text", CRISIS)
def test_crisis_message_gets_helpline_even_when_the_llm_says_low(user, text):
    data = say(user, text)
    assert data["risk_level"] == "HIGH"
    assert "14416" in data["support_message"]
    assert data["command"] is None and data["wellbeing_score"] <= 20


@pytest.mark.parametrize("text", EVERYDAY)
def test_everyday_language_is_not_treated_as_crisis(user, text):
    assert say(user, text)["risk_level"] == "LOW"


def test_crisis_is_caught_while_the_llm_is_down(user, groq):
    groq.error = RuntimeError("down")
    assert say(user, "I want to end my life")["risk_level"] == "HIGH"


def test_crisis_flagged_only_by_the_llm_also_gets_helpline(user, groq):
    groq.reply(reply="Toughen up.", wellbeing_score=30, risk_level="HIGH", command="play_mood:sad")
    data = say(user, "I wrote the letters and gave my things away")
    assert "14416" in data["support_message"] and "Toughen" not in data["support_message"]
    assert data["command"] is None and data["wellbeing_score"] <= 20


def test_llm_outage_is_reported_as_unknown_and_leaves_the_score_alone(user, groq):
    say(user, "hello")
    groq.error = RuntimeError("down")
    data = say(user, "still there?")
    assert data["risk_level"] == "UNKNOWN" and data["wellbeing_score"] == 60
    assert user.get("/api/logs").json()["logs"][-1]["wellbeing_score"] is None


def test_malformed_llm_output_does_not_invent_a_score(user, groq):
    groq.content = "not json"
    data = say(user, "hello")
    assert data["risk_level"] == "UNKNOWN" and data["wellbeing_score"] is None
    assert "not json" not in data["support_message"]


def test_out_of_range_llm_values_are_cleaned(user, groq):
    groq.reply(reply="ok", wellbeing_score=900, risk_level="banana", command=None)
    data = say(user, "hello")
    assert data["wellbeing_score"] == 100 and data["risk_level"] == "UNKNOWN"


def test_tough_love_is_switched_off_after_a_crisis_message(user, groq):
    say(user, "I want to end my life")
    say(user, "I guess")
    assert "GENTLE MODE" in groq.calls[-1][0]["content"]


def test_normal_chat_is_not_in_gentle_mode(user, groq):
    say(user, "hello")
    assert "GENTLE MODE" not in groq.calls[-1][0]["content"]


def test_history_and_score_survive_a_restart(user, groq):
    for i in range(4):
        say(user, f"m{i}")
    forget_everything_in_ram()
    assert user.get("/current-score").json()["score"] == 60
    groq.reply(reply="ok", wellbeing_score=100, risk_level="LOW", command="none")
    assert say(user, "after 1")["wellbeing_score"] == 72
    say(user, "after 2")
    # system prompt + 10 previous messages + the new one
    assert [len(c) for c in groq.calls[-2:]] == [1 + 8 + 1, 1 + 10 + 1]


def test_clearing_logs_clears_context_and_score(user, groq):
    say(user, "secret")
    user.delete("/api/logs")
    assert not isinstance(user.get("/current-score").json()["score"], int)
    say(user, "hello")
    assert len(groq.calls[-1]) == 2


def test_detected_text_emotion_reaches_the_llm(user, groq):
    say(user, "I failed the exam")
    assert "sadness" in signals(groq)


def test_english_only_emotion_model_is_not_used_for_hinglish(user, groq):
    groq.reply(reply="ok", wellbeing_score=80, risk_level="LOW", command="none", emotion="joy")
    say(user, "aaj ka din bahut accha tha yaar")
    assert user.get("/api/logs").json()["logs"][-1]["detected_emotion"] == "joy"
    assert signals(groq) == ""


def test_model_can_be_changed_without_touching_code(user, groq, monkeypatch):
    # Groq retires models a few times a year
    monkeypatch.setenv("GROQ_MODEL", "some/new-model")
    say(user, "hello")
    assert groq.model == "some/new-model"


# ---------- music that fits ----------

@pytest.mark.parametrize("text, chosen, played", [
    ("I feel so low today", "play_mood:sad", "play_mood:calm"),
    ("I feel so low today", "play_mood:melancholic", "play_mood:calm"),
    ("bahut sad laga jab wo chala gaya", "play_mood:sad", "play_mood:calm"),
    ("play something sad", "play_mood:sad", "play_mood:sad"),
    ("koi sad gaana sunao", "play_mood:sad", "play_mood:sad"),
    ("what a day", "play_mood:happy", "play_mood:happy"),
    ("play Channa Mereya", "play_song:Channa Mereya", "play_song:Channa Mereya"),
])
def test_sad_music_only_plays_when_asked_for(user, groq, text, chosen, played):
    groq.reply(reply="ok", wellbeing_score=30, risk_level="LOW", command=chosen)
    assert say(user, text)["command"] == played


def test_the_music_is_left_alone_soon_after_a_crisis(user, groq):
    say(user, "I want to end my life")
    groq.reply(reply="ok", wellbeing_score=30, risk_level="LOW", command="play_mood:calm")
    assert say(user, "I guess")["command"] is None
    assert say(user, "play some calm music")["command"] == "play_mood:calm"


def test_the_page_never_picks_sad_music_by_itself():
    with open(os.path.join(ROOT, "frontend", "script.js"), encoding="utf-8") as f:
        assert "sad acoustic" not in f.read()


# ---------- prompt size (Groq allows few tokens a minute) ----------

def system_prompt(groq):
    return groq.calls[-1][0]["content"]


def test_the_prompt_stays_short(user, groq):
    say(user, "I had a long day")
    assert len(system_prompt(groq)) < 3200  # it was 5400
    say(user, "I want to end my life")
    say(user, "I had a long day")
    assert len(system_prompt(groq)) < 3600


def test_what_changes_comes_last_so_groq_can_reuse_the_rest(user, groq):
    prompts = []
    for text in ("I had a long day", "yaar aaj ka din bahut lamba tha", "आज का दिन लंबा था"):
        say(user, text)
        prompts.append(system_prompt(groq))
    assert len(set(prompts)) == 3
    assert len(os.path.commonprefix(prompts)) > 0.85 * len(prompts[1])


@pytest.mark.parametrize("text, rule", [
    ("I had a long day", "Reply only in English"),
    ("yaar aaj ka din bahut lamba tha", "Reply only in Hinglish"),
    ("आज का दिन लंबा था", "Reply only in Hindi"),
])
def test_the_ai_is_told_which_language_to_use(user, groq, text, rule):
    say(user, text)
    assert rule in system_prompt(groq)


# ---------- long messages ----------

def test_a_long_message_is_accepted_and_shortened_only_for_the_llm(user, groq):
    text = "start " + "so much happened. " * 600 + "finish"
    say(user, text)
    sent = groq.calls[-1][-1]["content"]
    assert len(sent) < 4200 and sent.startswith("start") and sent.endswith("finish")
    say(user, "and then?")
    assert max(len(m["content"]) for m in groq.calls[-1][1:]) < 4200
    assert user.get("/api/logs").json()["logs"][0]["text"] == text


def test_a_crisis_at_the_end_of_a_long_message_is_caught(user):
    assert say(user, "so much happened. " * 600 + "I want to die")["risk_level"] == "HIGH"


# ---------- community board ----------

def test_a_crisis_post_gets_help_instead_of_being_published(user):
    data = user.post("/api/community/posts", json={"content": "I want to kill myself tonight"}).json()
    assert data["status"] == "not_posted" and data["risk_level"] == "HIGH" and "14416" in data["message"]
    assert user.get("/api/community/posts").json()["posts"] == []


def test_an_ordinary_post_is_published(user):
    assert user.post("/api/community/posts", json={"content": "Rough day, but I made it"}).json()["status"] == "success"
    assert len(user.get("/api/community/posts").json()["posts"]) == 1


# ---------- voice ----------

def speak(client, monkeypatch, transcript):
    def transcribe(data):
        if isinstance(transcript, Exception):
            raise transcript
        return transcript
    monkeypatch.setattr(main, "transcribe_audio", transcribe, raising=False)

    monkeypatch.setattr(main, "start_speech", lambda text, owner: "id")
    return client.post("/analyze-audio/", files={"audio": ("v.webm", b"x", "audio/webm")}).json()


def test_voice_reports_crisis(user, monkeypatch):
    data = speak(user, monkeypatch, "I want to kill myself")
    assert data["risk_level"] == "HIGH" and "14416" in data["reply"]


def test_voice_returns_the_wellbeing_score(user, monkeypatch):
    assert speak(user, monkeypatch, "hello there")["wellbeing_score"] == 60


def test_broken_speech_service_is_not_blamed_on_the_user(user, monkeypatch):
    from voice_emotion import SpeechServiceError
    data = speak(user, monkeypatch, SpeechServiceError("down"))
    assert "couldn't catch" not in data["reply"] and "type" in data["reply"]


def test_voice_endpoint_runs_off_the_event_loop():
    assert not inspect.iscoroutinefunction(main.analyze_audio)
