"""One chat turn, shared by text and voice so they can never behave differently."""
import re

from conversation_memory import (
    add_assistant_message,
    add_user_message,
    get_history,
    get_score,
    set_score,
)
from crisis import crisis_reply, detect_crisis
from database import get_recent_risks
from llm_response import generate_agent_response, get_reply_language
from text_emotion import detect_text_emotion

CRISIS_SCORE = 10          # used when we answer without asking the LLM
CRISIS_MAX_SCORE = 20      # top of the "severe distress" band
GENTLE_HOURS = 48          # no tough love for this long after a crisis


_SAD = re.compile(r"\b(sad|melanchol\w*|depress\w*|heartbr\w*|gloomy|dard|dukh\w*|uda+s\w*)\b|उदास|दुख|दर्द", re.I)
_ASKS_FOR_MUSIC = re.compile(
    r"\b(play|songs?|music|ga+na|ga+ne|suna(o|do)|baja(o|do))\b|गान|सुनाओ|बजाओ", re.I)


# The whole message must be a plain request: one extra word ("one LAST song") and
# the LLM's rating stands.
_ONLY_ASKS_FOR_MUSIC = re.compile(
    r"\s*(?:(?:please|can you|could you)\s+)?(?:play|put on)\s+(?:me\s+)?(?:some\s+|any\s+|a\s+)?"
    r"(?:(?:calm|calming|soft|relaxing|happy|lofi|lo-fi|piano|acoustic)\s*)?(?:music|songs?)?(?:\s+(?:please|now))?\s*[.!?]*\s*"
    r"|\s*(?:koi\s+|kuch\s+)?(?:acha\s+)?(?:ga+na|ga+ne|music)\s+(?:chala|baja|suna)(?:o|\s*do)\s*[.!?]*\s*"
    r"|\s*(?:कोई\s+)?(?:गाना|गाने|संगीत)\s+(?:चलाओ|बजाओ|सुनाओ)\s*[.!?।]*\s*", re.I)


def _suitable_music(command, text, gentle):
    """The LLM may offer mood music, but it must not deepen a low mood."""
    if not command or not command.startswith("play_mood:"):
        return command
    asked = _ASKS_FOR_MUSIC.search(text) or _ONLY_ASKS_FOR_MUSIC.fullmatch(text)
    if gentle and not asked:
        return None
    if _SAD.search(command) and not (asked and _SAD.search(text)):
        return "play_mood:calm"
    return command


def needs_gentleness(user_email):
    """Was there a crisis lately, noticed by the wording or by the LLM?"""
    return any(
        risk == "HIGH" or (risk is None and detect_crisis(text))
        for risk, text in get_recent_risks(user_email, GENTLE_HOURS)
    )


def _smooth(previous, new):
    return new if previous is None else int(previous * 0.7 + new * 0.3)


def process_turn(user_email: str, text: str) -> dict:
    history = get_history(user_email)
    previous = get_score(user_email)
    crisis_language = detect_crisis(text)
    emotion = None
    gentle = False

    if crisis_language:
        # Answer at once with vetted words; do not wait for, or trust, the LLM.
        response = {"wellbeing_score": CRISIS_SCORE, "risk_level": "HIGH", "emotion": None}
    else:
        signals = {}
        if get_reply_language(text) == "english":  # the text model only knows English
            emotion = detect_text_emotion(text)
            if emotion:
                signals["text"] = emotion
        gentle = needs_gentleness(user_email)
        response = generate_agent_response(text, history, signals, gentle)
        if gentle and response["risk_level"] == "HIGH" and _ONLY_ASKS_FOR_MUSIC.fullmatch(text):
            # It is rating the earlier crisis again, which was already answered
            response = {**response, "risk_level": "LOW", "wellbeing_score": None}

    raw_score = response["wellbeing_score"]
    wellbeing = previous if raw_score is None else _smooth(previous, raw_score)

    if response["risk_level"] == "HIGH":
        reply = crisis_reply(crisis_language or get_reply_language(text))
        command = music_query = None
        # A good week must not average a crisis away
        wellbeing = CRISIS_MAX_SCORE if wellbeing is None else min(wellbeing, CRISIS_MAX_SCORE)
        raw_score = wellbeing
    else:
        reply, command, music_query = (response[k] for k in ("reply", "command", "music_query"))
        command = _suitable_music(command, text, gentle)

    if raw_score is not None:
        set_score(wellbeing, user_email)
    add_user_message(
        text, user_email,
        # Only log a score that was actually measured this turn
        wellbeing_score=wellbeing if raw_score is not None else None,
        detected_emotion=emotion or response["emotion"],
        risk_level=response["risk_level"],
    )
    add_assistant_message(reply, user_email)

    return {
        "reply": reply,
        "command": command,
        "music_query": music_query,
        "wellbeing_score": wellbeing,
        "risk_level": response["risk_level"],
        "emotion": emotion or response["emotion"],
    }
