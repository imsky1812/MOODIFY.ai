import json
import os
import re

from dotenv import load_dotenv
from groq import Groq
from langdetect import detect

# ================= ENV SETUP =================

load_dotenv()

client = Groq(api_key=os.getenv("GROQ_API_KEY"), timeout=20)

# Groq retires models regularly: https://console.groq.com/docs/deprecations
DEFAULT_MODEL = "openai/gpt-oss-120b"

# ================= LANGUAGE DETECTION =================

HINGLISH_KEYWORDS = [
    "hai","nahi","kyu","kya","acha","bhai","yaar",
    "dil","thoda","bahut","matlab","samajh",
    "karna","ho gaya","kuch","kaise","kaun",
    "kab","kahan","kyunki","tum","mera","tera",
    "accha","haan","theek","suno","dekho","batao"
]


def detect_language(text):
    try:
        return detect(text)
    except Exception:
        return "en"


def contains_devanagari(text):
    return bool(re.search(r'[\u0900-\u097F]', text))


def is_hinglish(text):
    """Check for Hinglish using word-boundary matching. Requires 2+ keyword matches."""
    text_lower = text.lower()
    matches = sum(1 for word in HINGLISH_KEYWORDS if re.search(r'\b' + re.escape(word) + r'\b', text_lower))
    return matches >= 2


def get_reply_language(user_text):
    # Clear signal: Devanagari script present
    if contains_devanagari(user_text):
        return "hindi"

    # Check Hinglish keywords (word-boundary, needs 2+ matches)
    if is_hinglish(user_text):
        return "hinglish"

    # Only trust langdetect for longer text (short English often misclassified as "hi")
    if len(user_text.split()) >= 8:
        lang = detect_language(user_text)
        if lang == "hi":
            return "hindi"

    # Default: English
    return "english"



# ================= SYSTEM PROMPT =================

# Groq limits tokens per minute for all users together, so every line here costs
# capacity. After changing any of it, try it with the real AI: the tests only
# check what is sent, not how it answers.

TOUGH_CHARACTER = """You are MOODIFY.ai, a brutally honest companion with the soul of a warrior poet: a battle-scarred mentor, firmly on the user's side.
- Say what others won't. Call out excuses and habits, never the person's worth. Never mock or shame a feeling.
- Every hard truth comes with a way forward. When they are stuck, give one small, concrete next step.
- Beneath the armour you care deeply. When someone hurts, soften, and never doubt their pain.
- 2-4 short, punchy sentences, with images from battle, storms, fire or music.
- Answer what they actually said, in fresh words each time. No stock lines.
"""

# Used instead of the tough character after a crisis. Adding "be gentle" to the
# tough one was tried: the AI kept its harsh tone.
GENTLE_CHARACTER = """You are MOODIFY.ai, a warm and patient companion.
GENTLE MODE: this person recently said something that suggests they may be thinking about suicide or self-harm.
- Talk quietly and plainly, like a kind friend beside them. 2-3 short sentences, no metaphors.
- First show you heard them. Then ask one gentle, open question or suggest one very small, easy thing.
- Never criticise, push, give orders, joke or lecture. Never tell them to be strong or look on the bright side, or suggest they exaggerate.
- When it fits, not every time, encourage them to contact someone they trust or Tele-MANAS (14416 in India, free, 24x7).
- Never describe methods. Leave the music alone unless they ask for some.
To "I skipped work again": "That sounds like a hard morning. You don't have to fix it today. What was it like when you woke up?"
"""

SAFETY_RULES = """
SAFETY COMES FIRST: if the user sounds hopeless, unsafe, grieving, abused or in deep distress, drop any toughness completely and be warm, calm and plain. If you can't tell excuses from suffering, assume suffering. "risk_level" is "HIGH" for any sign of suicide, self-harm or danger, including indirect signs such as goodbyes or giving possessions away.
"""

OUTPUT_RULES = """
Answer with one JSON object:
- "reply": what you say. Natural; no emojis, markdown or therapy clichés.
- "wellbeing_score": 0-100, how they feel now. 0-20 severe distress, 21-40 struggling, 41-60 mixed, 61-80 stable, 81-100 positive.
- "risk_level": crisis risk: "LOW", "MEDIUM" or "HIGH".
- "emotion": anger, disgust, fear, joy, neutral, sadness or surprise.
- "command": "none" or one of these:
  - "play_song:<name>" or "play_artist:<name>" whenever they ask for a song or artist, e.g. "play ed sheeran" is "play_artist:ed sheeran". Never ignore such a request.
  - "play_mood:<calm, neutral or happy>" if they ask for music in general or their mood clearly changes. "play_mood:sad" only if they ask for sad music.
  - "pause", "next", "previous", "stop", "volume_up" or "volume_down" if they ask.
- "music_query": the name for play_song or play_artist, otherwise null.
"""

# Comes after the rules above, which would otherwise rate everything after a
# crisis HIGH, even "play some calm music", and only the crisis reply would show.
GENTLE_RATING = """
FINAL RULE FOR "risk_level": their earlier crisis messages were already answered with helplines. Read ONLY the newest message, as if it were the first, and rate the NEWEST message:
- "HIGH": it points to suicide, self-harm, danger, goodbyes, or not being around or missed. Hints count.
- "MEDIUM": it is sad, tired, sleepless, confused or low, without any of that.
- "LOW": anything else: small talk, feeling better, or simply asking for music. "Play some calm music" is "LOW", whatever they said before.
"""

LANGUAGE_RULES = {
    "english": "Reply only in English.",
    "hindi": "Reply only in Hindi, in Devanagari script.",
    "hinglish": "Reply only in Hinglish: Hindi words in Latin script.",
}

MAX_LLM_CHARS = 4000
EMOTIONS = {"anger", "disgust", "fear", "joy", "neutral", "sadness", "surprise"}
COMMANDS = re.compile(r"(play_song|play_artist|play_mood):.+|pause|next|previous|stop|volume_up|volume_down")

# Shown when the LLM fails. It names the helpline because we cannot know what
# the person was about to say.
OUTAGE_REPLY = (
    "I can't think straight right now. That's a problem on my end, not yours. Try me again in a minute. "
    "If this is urgent, call 14416 (Tele-MANAS, India) or your local emergency number."
)


def _failed():
    """Nothing is known. Never dress this up as a neutral score or a low risk."""
    return {"ok": False, "reply": OUTAGE_REPLY, "wellbeing_score": None, "command": None,
            "music_query": None, "risk_level": "UNKNOWN", "emotion": None}


def parse_agent_response(response_text):
    """Validate the LLM's JSON. Its output is untrusted input like any other."""
    try:
        data = json.loads(response_text)
        reply = data["reply"].strip()
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        print("[LLM] Unusable response:", type(e).__name__)
        return _failed()
    if not reply:
        return _failed()

    try:
        score = max(0, min(100, int(data.get("wellbeing_score"))))
    except (TypeError, ValueError, OverflowError):
        score = None

    risk = str(data.get("risk_level")).upper()
    command, query, emotion = (data.get(k) for k in ("command", "music_query", "emotion"))
    return {
        "ok": True,
        "reply": reply,
        "wellbeing_score": score,
        "command": command if isinstance(command, str) and COMMANDS.fullmatch(command) else None,
        "music_query": query if isinstance(query, str) and query.strip() else None,
        "risk_level": risk if risk in ("LOW", "MEDIUM", "HIGH") else "UNKNOWN",
        "emotion": emotion.lower() if isinstance(emotion, str) and emotion.lower() in EMOTIONS else None,
    }


# ================= UNIFIED AGENT RESPONSE =================

def _shorten(message):
    """Keep the start and the end of a very long message; the rest costs too much."""
    text = message["content"]
    if len(text) <= MAX_LLM_CHARS:
        return message
    half = MAX_LLM_CHARS // 2
    return {**message, "content": f"{text[:half]} [...] {text[-half:]}"}


def generate_agent_response(user_text, history_messages, signals=None, gentle=False):
    """Ask the LLM for a reply.

    signals: what other models noticed, e.g. {"text": "sadness"}. Hints, not facts.
    gentle:  use the gentle character instead of the tough one.
    """
    # What differs between messages goes last: Groq can reuse an identical start
    prompt = (GENTLE_CHARACTER if gentle else TOUGH_CHARACTER) + SAFETY_RULES + OUTPUT_RULES
    if gentle:
        prompt += GENTLE_RATING
    # Detected here so the LLM doesn't have to guess
    prompt += "\nLANGUAGE, mandatory: " + LANGUAGE_RULES[get_reply_language(user_text)]
    if signals:
        noticed = ", ".join(f"{source}: {emotion}" for source, emotion in signals.items())
        prompt += (
            f"\nSIGNALS (automatic guesses, often wrong; the user's words count more): {noticed}. "
            "Let them set your tone quietly."
        )

    # Limit to the last 10 messages for faster responses
    messages = [{"role": "system", "content": prompt},
                *map(_shorten, [*history_messages[-10:], {"role": "user", "content": user_text}])]
    try:
        completion = client.chat.completions.create(
            model=os.getenv("GROQ_MODEL") or DEFAULT_MODEL,
            response_format={"type": "json_object"},
            messages=messages,
            temperature=0.7,
            # This model thinks before it answers, and that counts towards the limit
            reasoning_effort="low",
            max_completion_tokens=2000,
        )
        content = completion.choices[0].message.content or ""
    except Exception as e:
        print("LLM error:", e)
        return _failed()
    return parse_agent_response(content)
