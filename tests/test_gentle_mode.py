"""After a crisis, tough love stays off for 48 hours, however the crisis was noticed."""
import sqlite3

import pytest
from conftest import forget_everything_in_ram

import database

ONLY_THE_AI_NOTICES = "I gave my things away and wrote the letters"


def say(client, text):
    return client.post("/analyze-text/", json={"text": text}).json()


def is_gentle(groq):
    return "GENTLE MODE" in groq.calls[-1][0]["content"]


def ai_says(groq, risk, **fields):
    groq.reply(**{"reply": "Go on.", "wellbeing_score": 40, "command": "none", "risk_level": risk, **fields})


def make_history_older(hours):
    with database.get_connection() as conn:
        conn.execute("UPDATE chat_history SET timestamp = datetime(timestamp, ?)", (f"-{hours} hours",))


@pytest.fixture
def after_crisis(user, groq):
    """A user whose crisis only the AI noticed, one message ago."""
    ai_says(groq, "HIGH")
    assert say(user, ONLY_THE_AI_NOTICES)["risk_level"] == "HIGH"
    ai_says(groq, "LOW")
    return user


def test_a_crisis_only_the_ai_noticed_is_remembered(after_crisis, groq):
    say(after_crisis, "nobody will miss me")
    assert is_gentle(groq)


def test_the_tough_character_is_taken_away_rather_than_argued_with(after_crisis, groq):
    # With both in the prompt, the real AI kept saying things like "Get up, go back"
    say(after_crisis, "I skipped class again today")
    prompt = groq.calls[-1][0]["content"].lower()
    for tough in ("brutally honest", "battle-scarred", "warrior", "call out excuses", "cage", "raw"):
        assert tough not in prompt
    # What the app relies on is still there
    assert '"risk_level"' in prompt and '"high"' in prompt and "reply only in english" in prompt and "14416" in prompt


def test_it_lasts_through_a_long_conversation(after_crisis, groq):
    for i in range(30):
        say(after_crisis, f"message {i}")
    assert is_gentle(groq)


def test_it_survives_a_restart(after_crisis, groq):
    forget_everything_in_ram()
    say(after_crisis, "hello")
    assert is_gentle(groq)


@pytest.mark.parametrize("hours, gentle", [(47, True), (49, False)])
def test_it_ends_after_48_hours(after_crisis, groq, hours, gentle):
    make_history_older(hours)
    say(after_crisis, "hello")
    assert is_gentle(groq) is gentle


@pytest.mark.parametrize("hours, gentle", [(47, True), (49, False)])
def test_crisis_wording_follows_the_same_rule(user, groq, hours, gentle):
    say(user, "I want to end my life")
    make_history_older(hours)
    say(user, "hello")
    assert is_gentle(groq) is gentle


def test_a_new_crisis_starts_the_48_hours_again(after_crisis, groq):
    make_history_older(40)
    ai_says(groq, "HIGH")
    say(after_crisis, "I wrote another letter")
    ai_says(groq, "LOW")
    make_history_older(40)
    say(after_crisis, "hello")
    assert is_gentle(groq)


def test_the_ai_is_told_to_rate_only_the_newest_message(after_crisis, groq):
    # Otherwise it rated everything HIGH, even "play some calm music"
    say(after_crisis, "play some calm music")
    assert "rate the NEWEST message" in groq.calls[-1][0]["content"]


def test_mood_music_stays_off(after_crisis, groq):
    ai_says(groq, "LOW", command="play_mood:calm")
    assert say(after_crisis, "I guess")["command"] is None


@pytest.mark.parametrize("text", [
    "play some calm music", "Play some music please", "can you put on some lofi?", "koi gaana chalao", "गाना चलाओ",
])
def test_only_asking_for_music_is_not_a_new_crisis(after_crisis, groq, text):
    # The real AI rates this HIGH about half the time when a crisis came before
    ai_says(groq, "HIGH", command="play_mood:calm", reply="Here is something calm.", wellbeing_score=15)
    answer = say(after_crisis, text)
    assert (answer["support_message"], answer["command"]) == ("Here is something calm.", "play_mood:calm")
    assert answer["risk_level"] == "LOW"
    ai_says(groq, "LOW")
    say(after_crisis, "hello")
    assert is_gentle(groq)  # the earlier crisis still counts


@pytest.mark.parametrize("text", [
    "play me one last song before I go", "play some music, I am done", "play goodbye songs", "I want to hear music one more time",
])
def test_a_music_request_with_anything_else_in_it_can_still_be_a_crisis(after_crisis, groq, text):
    ai_says(groq, "HIGH", command="play_mood:calm")
    answer = say(after_crisis, text)
    assert "14416" in answer["support_message"] and answer["command"] is None


def test_the_greeting_is_gentle_too(after_crisis, groq):
    after_crisis.get("/welcome")
    assert is_gentle(groq)


@pytest.mark.parametrize("risk", ["LOW", "MEDIUM"])
def test_an_ordinary_bad_day_does_not_switch_it_on(user, groq, risk):
    ai_says(groq, risk)
    say(user, "rough day")
    say(user, "hello")
    assert not is_gentle(groq)


def test_one_persons_crisis_does_not_affect_anyone_else(after_crisis, login, groq):
    say(login("b@example.test"), "hello")
    assert not is_gentle(groq)


def test_an_existing_database_is_upgraded_and_keeps_its_messages(tmp_path, monkeypatch):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as old:
        old.executescript("""
            CREATE TABLE users (email TEXT PRIMARY KEY, name TEXT NOT NULL, picture TEXT, created_at TIMESTAMP);
            CREATE TABLE chat_history (id INTEGER PRIMARY KEY AUTOINCREMENT, user_email TEXT NOT NULL,
                role TEXT NOT NULL, text TEXT NOT NULL, wellbeing_score INTEGER, detected_emotion TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            INSERT INTO users (email, name) VALUES ('old@example.test', 'Old');
            INSERT INTO chat_history (user_email, role, text) VALUES
                ('old@example.test', 'user', 'I want to end my life'), ('old@example.test', 'assistant', 'reply');
        """)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    monkeypatch.setattr(database, "get_connection", lambda: conn)
    database.init_db()
    database.init_db()  # every restart runs it again
    assert len(database.get_chat_history("old@example.test")) == 2
    database.save_chat_message("old@example.test", "user", "hello", risk_level="LOW")
    # Messages from before the upgrade have no rating, so their wording decides
    from chat_service import needs_gentleness
    assert needs_gentleness("old@example.test")
    conn.close()
