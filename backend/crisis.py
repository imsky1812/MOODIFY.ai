"""Crisis detection that does not depend on the LLM.

Runs before every LLM call, so it works during an outage and cannot be
out-voted by the model. It errs towards catching too much: a needless
helpline message costs little, a missed one may not.

Pattern matching will still miss indirect wording. The LLM's own risk level
is the second net, and neither replaces a trained person.
"""
import re
import unicodedata

# Removed before matching, so "I cut myself shaving" is harmless while
# "I cut myself shaving and I want to die" is not. Keep these narrow: everything
# listed here is something nobody would be offered help for.
_HARMLESS = r"""
    \b(cut|hurt)\s+my\s?self\s+((while|when\s+i\s+was)\s+)?
      (shaving|cooking|chopping|gardening|running|exercising|cycling|climbing|skating
      |playing\s+(football|cricket|basketball|tennis|badminton|outside))\b
  | \btak(e|ing)\s+my\s+life\s+(back|seriously|in\s+a\s+(new|better|different)\s+direction)\b
  | \boverdos(e|ed|ing)\s+on\s+(chocolates?|caffeine|coffee|sugar|sweets|memes)\b
  | \b(die|dying)\s+(laughing|of\s+(laughter|embarrassment|boredom|curiosity)|my\s+hair)\b
  | \b(not|never|isn'?t)\s+suicidal\b
  | \b(bhoo?kh?|ha[ns]*si|garmi|thand)\s+se\s+mar\s+ja\w*
  | \b(chai|coffee|khane|paani|phone|wifi)\s+ke\s+bina\s+(main?\s+)?mar\s+ja\w*
  | (भूख|हंसी|हँसी|गर्मी|ठंड)\s+से\s+मर\s+जा\w*
"""

_ENGLISH = r"""
    \b(kill|killing|hurt|hurting|harm|harming|cut|cutting|hang|hanging)\s+my\s?self\b
  | \b(end|ending|take|taking)\s+my\s+(own\s+)?life\b
  | \b(end|ending)\s+it\s+all\b
  | \b(want\s+to|wanna|going\s+to|gonna)\s+end\s+(it|things)\s*(tonight|now|today|[.!,]|$)
  | \b(suicid|sucid|suisid)(e|al)\b(?!\s+squad)
  | \bunalive\b
  | \b(wanna|gonna|want\s+to|going\s+to|will|should|might)\s+kms\b | ^\W*kms\W*$
  | \b(want|wnat|wanna|gonna|wish|going|ready|plan|planning|decided)\s+
      (too?\s+|2\s+|i\s+(was|were)\s+)?(just\s+)?(die+|dead)\b
  | \bi\s+(could|should|might)\s+(as\s+well\s+|just\s+|be\s+)*(die|dead)\b
  | \bi(\s+would|'?d)\s+(rather|better)\s+(just\s+|be\s+)*(die|dead)\b
  | \b(feel\s+like|thinking\s+(about|of)|think\s+(about|of)|thought\s+(about|of))\s+(dying|death)\b
  | \bbetter\s+(off\s+)?(dead|without\s+me|if\s+i\s+(was|were)\s+(gone|dead))\b
  | \b(nobody|no\s?one)\s+(would|will)\s+(even\s+)?(care|notice|miss\s+me)\s+if\s+i\s+(died?|disappeared|was\s+gone|were\s+gone)\b
  | \b(don'?t|do\s+not|never)\s+(want\s+to|wanna)\s+(live|exist|wake\s+up|be\s+(alive|here\s+anymore))\b
  | \b(can'?t|cannot)\s+(live|go\s+on)\s+(any\s?more|like\s+this|living)\b
  | \bno\s+(reason|point)\s+(to|in)\s+(live|living)\b
  | \bnothing\s+(left\s+)?to\s+live\s+for\b
  | \b(isn'?t|not)\s+worth\s+living\b
  | \bwish\s+i\s+(was|were|had|wasn'?t|weren'?t|could)\s+(just\s+|never\s+|not\s+|been\s+)*(born|alive|die)\b
  | \b(hope|wish)\s+i\s+(never|don'?t|didn'?t|wouldn'?t|won'?t)\s+(ever\s+)?wake\s+up\b
  | \bsleep\s+and\s+(never|not)\s+wake\b
  | \bdisappear\s+forever\b
  | \bwant\s+(my\s+life|it\s+all|everything)\s+to\s+(end|stop|be\s+over)\b
  | \b(way|ways)\s+to\s+die\b | \btake\s+to\s+die\b
  | \b(slit|cut|slash)(ting|ing)?\s+my\s+(own\s+)?(wrists?|veins?|throat)\b
  | \b(been|started)\s+cutting\s+again\b
  | \bself[\s-]?harm
  | \boverdos(e|ed|ing)\b
  | \b(took|take|taken|taking|swallow(ed|ing)?)\s+(all\s+((of\s+)?(my|the|these)\s+)?|a\s+(lot|bunch|handful|bottle)\s+of\s+|too\s+many\s+)
      (sleeping\s+)?(pills|tablets)\b
  | \bjump(ing)?\s+(off|from|in\s+front\s+of)\s+(the|a|my|this)\s+(roof|terrace|bridge|building|balcony|cliff|train)\b
"""

# Latin-script Hindi has no fixed spelling: nahi/nhi/nai, jeena/jina, hai/h
_NAHI = r"(n[ae]?h(i|in|ee)|nai)"
_HINGLISH = rf"""
    \bm(a)?r(na|\s+ja{{1,2}}na)\s+(chah?t|chah?i|hai?\b|h\b)
  | \bmar\s+jau+n?(g[aie])?\b
  | \bmarne\s+(ka|ki)\s+(mann?|dil|ichh?a)\b
  | \bj(e+|i)na\s+(hi\s+)?{_NAHI}\b(?!\s+(sikh|aat))
  | \b{_NAHI}\s+j(e+|i)na\b
  | \bj(e+|i)ne\s+(ka|ki)\s+(koi\s+)?(mann?|ichh?a|dil|matlab|fay?da|wajah)\s+{_NAHI}\b
  | \bkhud\s?-?kh?ush?i\b
  | \ba{{1,2}}tm[a]?\s?-?hatya\b
  | \bjaan\s+(de\s+d(u|oo)|dena\s+chah?)
  | \bapni\s+jaan\s+le\b
  | \b(khud|apne\s+aap)\s+ko\s+(khatam|maar|nuksan|hurt|kaat)
  | \b(haa?th|nas|naas|kalai)\s+kaat\s+l
  | \b(zindagi|life)\s+khatam\s+kar
  | \bsab\s+(kuch\s+)?khatam\s+kar(na\s+chah?|\s+de)
  | \b(ph|f)aa?n?si\s+laga
  | \b(chh?at|terrace|building|pul|bridge|balcony)\s+se\s+k(oo|u)d\b
  | \b(zeher|zehar|zahar|zaher|jahar|jeher)\s+(kha|pee|pi)
  | \b(sab\s+mere\s+bina|mere\s+bina\s+sab)\s+(khush|behtar|theek)
  | \bsab\s+(pe|par)\s+bojh\b
  | \bkaa?sh\s+(main?|mai)\s+(paida|mar\s+ja)
  | \bkabhi\s+na(hi)?\s+uth
  | \bduniya\s+(me|mein|main)\s+{_NAHI}\s+r[ae]h
  | \bduniya\s+se\s+jana\s+chah?
"""

# Matched after _normalise(), so no dotted letters and no chandrabindu here
_HINDI = r"""
    आत्म\s?हत्या | खुदकुशी | सुसाइड
  | मर(ना|\s+जाना)\s+(चाह|है) | मर\s+जाऊ | मरने\s+का\s+(मन|दिल|जी)
  | जीना\s+(ही\s+)?नहीं | नहीं\s+जीना
  | जीने\s+(का|की)\s+(कोई\s+)?(मन|दिल|इच्छा|मतलब|वजह)\s+नहीं
  | जान\s+(दे\s+द|देना\s+चाह) | अपनी\s+जान\s+ले
  | (जिंदगी|जिन्दगी|जीवन)\s+खत्म\s+कर
  | (खुद|अपने\s+आप)\s+को\s+(खत्म|मार|नुकसान|काट)
  | (हाथ|नस|कलाई)\s+काट\s+ल
  | फांसी\s+लगा | जहर\s+(खा|पी) | (छत|पुल|बिल्डिंग)\s+से\s+कूद
  | (सब\s+मेरे\s+बिना|मेरे\s+बिना\s+सब)\s+(खुश|बेहतर|ठीक) | सब\s+पर\s+बोझ
  | काश\s+मैं\s+(पैदा|मर) | दुनिया\s+में\s+नहीं\s+रह
"""


def _normalise(text: str) -> str:
    """One spelling for letters that can be typed or transcribed several ways."""
    text = unicodedata.normalize("NFC", text).replace("\u2019", "'").replace("\u2018", "'")
    return text.replace("\u093c", "").replace("\u0901", "\u0902")  # ज़ → ज, फाँ → फां


_FLAGS = re.I | re.X
_IGNORE = re.compile(_normalise(_HARMLESS), _FLAGS)
_PATTERNS = tuple(
    (language, re.compile(_normalise(pattern), _FLAGS))
    for language, pattern in (("hindi", _HINDI), ("hinglish", _HINGLISH), ("english", _ENGLISH))
)


def detect_crisis(text: str):
    """Return the language of the crisis wording found, or None."""
    text = _IGNORE.sub(" ", _normalise(text))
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
