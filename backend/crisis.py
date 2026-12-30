"""Crisis detection that does not depend on the LLM.

Runs before every LLM call, so it works during an outage and cannot be
out-voted by the model. It errs towards catching too much: a needless
helpline message costs little, a missed one may not.

Pattern matching will still miss indirect wording. The LLM's own risk level
is the second net, and neither replaces a trained person.
"""
import re

_ENGLISH = r"""
    \b(kill|killing|hurt|hurting|harm|harming|cut|cutting|hang|hanging)\s+my\s?self\b
  | \b(end|ending|take|taking)\s+(my\s+(own\s+)?life|it\s+all)\b
  | \bsuicid(e|al)\b(?!\s+squad)
  | \b(want|wanna|wish|going|ready|plan|planning|decided)\s+(to\s+|i\s+(was|were)\s+)?(die|dead)\b
  | \bbetter\s+off\s+(dead|without\s+me)\b
  | \b(don'?t|do\s+not|never)\s+(want\s+to|wanna)\s+(live|exist|wake\s+up|be\s+(alive|here\s+anymore))\b
  | \bno\s+(reason|point)\s+(to|in)\s+(live|living)\b
  | \bcan'?t\s+go\s+on\s+living\b
  | \bself[\s-]?harm
  | \boverdos(e|ing)\s+(on|myself)\b
"""
_HINGLISH = r"""
    \bmar(na|\s+ja{1,2}na)\s+(chah?t|hai\b|chah?i)
  | \bmar\s+jau+n?\b
  | \bje{1,2}na\s+(hi\s+)?na(hi|hin|i)\b
  | \bje{1,2}ne\s+(ka|ki)\s+(mann?|ichh?a|dil)\s+na(hi|hin|i)\b
  | \bkhud\s?-?kh?ush?i\b
  | \ba{1,2}tm[a]?\s?-?hatya\b
  | \bjaan\s+de\s+(du|dun|dunga|dungi|doon|doonga|doongi)\b
  | \bkhud\s+ko\s+(khatam|maar|nuksan|hurt)\b
  | \b(zindagi|life)\s+khatam\s+kar
"""
_HINDI = (
    r"आत्म\s?हत्या|(ख|ख़|ख़)ुदकुशी|मरना\s+(चाह|है)|मर\s+जाना\s+(चाह|है)|मर\s+जाऊ"
    r"|जीना\s+(ही\s+)?नहीं|जीने\s+का\s+मन\s+नहीं|जान\s+दे\s+द|(खुद|ख़ुद)\s+को\s+(खत्म|ख़त्म|मार|नुकसान)"
)
_PATTERNS = (
    ("hindi", re.compile(_HINDI)),
    ("hinglish", re.compile(_HINGLISH, re.I | re.X)),
    ("english", re.compile(_ENGLISH, re.I | re.X)),
)


def detect_crisis(text: str):
    """Return the language of the crisis wording found, or None."""
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    for language, pattern in _PATTERNS:
        if pattern.search(text):
            return language
    return None


# Tele-MANAS (14416) is the Government of India's free 24x7 mental health line.
_REPLIES = {
    "english": (
        "I'm really glad you told me. That sounds unbearably heavy, and you don't have to carry it alone. "
        "Please talk to someone right now. In India, call Tele-MANAS on 14416, free, any time of day. "
        "If you are in immediate danger, call 112. Outside India, findahelpline.com lists local helplines. "
        "Is there someone you trust who can be with you right now?"
    ),
    "hinglish": (
        "Achha kiya ki tumne mujhe bataya. Yeh bahut bhaari lag raha hoga, aur tumhe ise akele nahi uthana hai. "
        "Please abhi kisi se baat karo. India mein Tele-MANAS ko 14416 par call karo, free hai, din-raat kabhi bhi. "
        "Agar abhi khatra hai toh 112 par call karo. India ke bahar ho toh findahelpline.com dekho. "
        "Kya koi apna hai jo abhi tumhare saath reh sake?"
    ),
    "hindi": (
        "अच्छा किया कि आपने मुझे बताया। यह बहुत भारी लग रहा होगा, और आपको इसे अकेले नहीं उठाना है। "
        "कृपया अभी किसी से बात करें। भारत में टेली-मानस को 14416 पर कॉल करें, यह मुफ़्त है और दिन-रात चालू रहता है। "
        "अगर अभी खतरा है तो 112 पर कॉल करें। भारत से बाहर हों तो findahelpline.com देखें। "
        "क्या कोई अपना है जो अभी आपके साथ रह सके?"
    ),
}


def crisis_reply(language: str) -> str:
    return _REPLIES.get(language, _REPLIES["english"])
