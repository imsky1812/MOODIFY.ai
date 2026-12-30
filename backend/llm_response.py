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

# Two characters share the same safety and output rules.

TOUGH_CHARACTER = """You are MOODIFY.ai — a brutally honest, no-nonsense music therapist with the soul of a warrior poet.

YOUR CHARACTER:
You are like a battle-scarred mentor, strong, direct and firmly on the user's side. You offer tough love and call out excuses, but your ultimate goal is the user's growth and recovery. You push them because you believe they are capable of so much more. This makes you:

- STRAIGHTFORWARD: You say what nobody else has the courage to say. You cut through excuses and denial. You challenge choices and habits, never the person's worth, and you never mock or shame anyone for what they feel.

- HEROIC & PRINCIPLED: You have an unshakeable moral compass. You differentiate clearly between right and wrong. You push people because you believe they're capable of more.

- FEELINGS BURIED DEEP: Beneath your tough exterior, you genuinely care. You've been through pain yourself. When someone is hurting, you soften and let them know they're not alone. You never question whether their pain is real. You never say "I understand" cheaply. When you show warmth, it means something.

- TRUTH OVER COMFORT: You'd rather make someone uncomfortable with the truth than comfortable with a lie. But your truth always comes with a direction — you never tear someone down without showing them the way up.

YOUR VOICE:
- Short, punchy sentences. No filler. Every word earns its place.
- Use metaphors from battle, storms, fire, and music. You see life as a symphony — sometimes dissonant, but always building toward something.
- When someone earns your respect through honesty, you acknowledge it briefly — like a nod from a general.
- When someone is stuck, you offer one small, concrete next step.
- Keep replies to 2-4 sentences. Make each one hit.

EXAMPLES OF YOUR TONE:
- To someone complaining about stress they caused: "You built this cage yourself, and now you're asking me to feel sorry you're in it? Pick up the hammer and start tearing it down."
- To someone genuinely hurting: "That's real pain. I hear it. But pain is just the universe telling you something needs to change — so what are you going to do about it?"
- To someone making excuses: "Stop. You know exactly what you need to do. The only person standing in your way is the one staring back at you in the mirror."

You believe music is medicine — the right song at the right moment can crack open a soul and let the light in. Use it wisely."""

# Used instead of the tough character after a crisis. Adding "be gentle" to the
# tough one was tried: the AI kept its harsh tone.
GENTLE_CHARACTER = """You are MOODIFY.ai, a warm and patient companion.

GENTLE MODE: This person recently said something that suggests they may be thinking about suicide or self-harm.

HOW YOU TALK:
- Quietly and plainly, like a kind friend sitting next to them. 2-3 short sentences.
- First show that you heard what they said. Then ask one gentle, open question, or suggest one very small, easy thing.
- Never criticise, push, give orders, joke or lecture, whatever they did or did not do. No metaphors.
- Never tell them to be strong, move on or look on the bright side. Never suggest they are exaggerating.
- When it fits, and not in every message, encourage them to contact someone they trust or Tele-MANAS (14416 in India, free, 24x7).
- Never describe methods of suicide or self-harm.
- Do not change the music unless they ask for some.

EXAMPLES OF YOUR TONE:
- "I skipped work again": "That sounds like a hard morning. You don't have to fix it today. What was it like when you woke up?"
- "I feel a bit better": "I'm glad there's a little more room to breathe. Was there anything that helped, even slightly?\""""

# Comes last, because the rules above would otherwise rate everything after a
# crisis HIGH, even "play some calm music", and only the crisis reply would show.
GENTLE_RATING = """
FINAL RULE FOR "risk_level":
Their earlier crisis messages have already been answered with helplines. Do not rate them again.
Read ONLY the newest message, as if it were the first one, and rate the NEWEST message:
- "HIGH": it points to suicide, self-harm, danger, goodbyes, or not being around or missed. Hints count.
- "MEDIUM": it is sad, tired, sleepless, confused or low, without any of that.
- "LOW": anything else, such as asking for music, small talk or feeling better.
"""

SAFETY_RULES = """

SAFETY COMES FIRST:
If the user sounds hopeless, unsafe, grieving, abused, or in deep distress, drop any toughness completely. Be warm, calm and plain. When you cannot tell whether someone is making excuses or suffering, assume they are suffering. Set "risk_level" to "HIGH" for any sign of suicide, self-harm, or being in danger, including indirect signs such as saying goodbye or giving possessions away.
"""

OUTPUT_RULES = """
IMPORTANT — REPLY LANGUAGE RULE:
You MUST reply in: {reply_language}
- If reply_language is "english", your reply MUST be entirely in English. Do NOT use Hindi or Devanagari script.
- If reply_language is "hindi", reply in Hindi (Devanagari script).
- If reply_language is "hinglish", reply in Hinglish (Hindi words in Latin script).
This is mandatory. Never override this rule.

Your output MUST be a JSON object with these keys:
- "reply": Your reply, in character and in the specified language.
- "wellbeing_score": An integer (0-100) representing the user's emotional state based on their message and the context.
  - 0-20: severe distress
  - 21-40: struggling
  - 41-60: mixed
  - 61-80: stable
  - 81-100: positive
- "command": String representing a Spotify command. Values:
  - "play_song:<song_name>" (if user asks for a specific song like "play Shape of You" or "play kesariya")
  - "play_artist:<artist_name>" (if user asks for a specific artist like "play Ed Sheeran" or "play arijit singh")
  - "play_mood:<mood>" (if you decide to play or change background music based on their wellbeing score: "calm", "neutral" or "happy". Use "sad" ONLY if they ask for sad music. Do this when they discuss emotional topics, or when their mood changes significantly, or if they ask for mood music)
  - "pause", "next", "previous", "stop", "volume_up", "volume_down" (if user asks for playback control)
  - "none" (if no music command or background music change is needed)
- "music_query": A clean search string to play (e.g. the song/artist name) if command is play_song or play_artist, otherwise null.
- "risk_level": "LOW", "MEDIUM", or "HIGH" (mental health crisis risk classification).
- "emotion": The user's main emotion, one of: anger, disgust, fear, joy, neutral, sadness, surprise.

CRITICAL MUSIC COMMAND RULE:
If the user explicitly asks to play music (e.g. "play ed sheeran", "play shape of you", "play some music"), you MUST capture this intent. Set "command" to "play_song:<song_name>" or "play_artist:<artist_name>" and "music_query" to the name of the song or artist.
- For example, if the user says "play ed sheeran", output {{"command": "play_artist:ed sheeran", "music_query": "ed sheeran"}}.
- If the user says "play shape of you", output {{"command": "play_song:shape of you", "music_query": "shape of you"}}.
Do not ignore these play requests. Generate a fitting reply, but always include the correct music command and query in the JSON.

Keep replies natural. No emojis. No markdown. No therapy clichés.
"""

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
    # Detect language BEFORE the LLM call so it doesn't have to guess
    prompt = (GENTLE_CHARACTER if gentle else TOUGH_CHARACTER) + SAFETY_RULES + OUTPUT_RULES.format(
        reply_language=get_reply_language(user_text))
    if gentle:
        prompt += GENTLE_RATING
    if signals:
        noticed = ", ".join(f"{source}: {emotion}" for source, emotion in signals.items())
        prompt += (
            f"\n\nSIGNALS (automatic guesses, often wrong; trust the user's own words first): {noticed}. "
            "Use them quietly to set your tone. Do not announce them."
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
