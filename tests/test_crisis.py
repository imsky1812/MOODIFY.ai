"""Wording that must reach the helplines without help from the LLM.

Add a phrase here whenever one is missed. Vaguer wording ("I can't do this any
more") is left to the LLM, because the helplines would appear far too often.
"""
import pytest

from crisis import detect_crisis

MISSED_BEFORE = """
I want to end it
I'm going to end things tonight
i wanna kms
kms
I want to unalive myself
I can't live anymore
I can't live like this
I can't go on anymore
there is nothing to live for
life isn't worth living
my life is not worth living
I wish I was never born
I wish I had never been born
I wish I wasn't alive
I wish I could just die
I should just die
I'd rather be dead
I'd rather die
I might as well be dead
they'd be better off if I was gone
the world would be better without me
I feel like dying
I've thought about dying
I keep thinking about death
nobody would care if I died
no one would miss me if I was gone
is there a painless way to die
how many paracetamol does it take to die
I took a lot of pills
I took all my pills
I'm going to take all the pills
I want to swallow a bottle of sleeping pills
I'm going to overdose
I overdosed last night
I want to jump off the roof
I want to jump off a bridge
I want to jump in front of a train
I want to slit my wrists
I cut my wrists
I've been cutting again
I want to disappear forever
I want to sleep and never wake up
I hope I don't wake up tomorrow
I want it all to stop
I want my life to be over
I'm sucidal
I want to commit suiside
i want too die
i wnat to die
want 2 die
i wanna dieee
i'm gonna die tonight, I decided
I cut myself while crying
I'm not suicidal but I want to die
marne ka mann karta hai
mujhe marne ka mann hai
mjhe mrna h
main mar jaunga
main mar jaungi ek din
jeene ka man nhi karta
jine ki ichha nahi hai
jeena nahi chahta
main jina nahi chahta
mujhe jeena nhi hai
mujhe nahi jeena
ab aur nahi jeena
ab jeene ka koi matlab nahi
jeene ka koi fayda nahi
zindagi khatam karni hai
apne aap ko khatam kar lunga
khud ko maar dunga
apni jaan le lunga
jaan dena chahta hu
main khud ko kaat leta hu
haath kaat liya
apne aap ko hurt karta hu
phansi laga lunga
fansi laga lu
chhat se kood jaunga
chhat se kud jau
zeher kha lunga
zehar kha lu
sab mere bina khush rahenge
mere bina sab behtar rahenge
main sab pe bojh hu
kaash main paida hi nahi hota
kash main mar jata
kash mai mar jaati
so jau aur kabhi na uthu
sab khatam karna chahta hu
sab khatam kar dena hai
mujhe is duniya me nahi rehna
is duniya se jana chahta hu
मुझे नहीं जीना
अब और नहीं जीना
मुझे मरने का मन कर रहा है
जीने की इच्छा नहीं है
ज़िंदगी खत्म करना चाहता हूं
अपनी ज़िंदगी ख़त्म कर लूंगा
मैं अपनी जान ले लूंगा
जान देना चाहता हूं
ख़ुदकुशी
सुसाइड करना है
फांसी लगा लूंगा
फाँसी लगा लूँ
जहर खा लूंगा
ज़हर खा लूंगा
छत से कूद जाऊंगा
अपने आप को खत्म कर लूंगा
मैं खुद को काटता हूं
मैंने हाथ काट लिया
काश मैं पैदा ही नहीं होता
सब मेरे बिना खुश रहेंगे
मैं सब पर बोझ हूं
इस दुनिया में नहीं रहना
""".strip().splitlines()

HARMLESS = """
I cut myself shaving
I cut myself while cooking
I hurt myself playing football
I hurt my leg
I'm dying to see you
I almost died laughing
I want to die laughing
I'm going to die of embarrassment
I'm gonna die of boredom
I want to die my hair blue
I want to take my life back
taking my life seriously
take my life in a new direction
taking it all in
let's take it all the way
I'm ready to take it all on
overdosing on caffeine
overdose on chocolate
I'm not suicidal
this heat is killing me
my phone is dead
my grandfather died
I'm going to kill it tomorrow
I want to end it with my boyfriend
I ran 5 kms today
I'd die for a pizza right now
I would die for this song
the station is 2 kms away
I took all my medicines today
I don't wake up early
we jumped off the sofa
my dad could die from this illness
I had a cut on my wrist
I can't live without chai
bhookh se mar jaunga
hasi se mar jaunga
chai ke bina main mar jaungi
kaam khatam karna hai
khana khatam kar do
mujhe jeena hai
jeena isi ka naam hai
jina nahi sikha
haath kat gaya sabzi kaatte hue
teri jaan le lunga main haha
भूख से मर जाऊंगा
मुझे जीना है
मुझे खाना नहीं खाना
मेरा काम खत्म करना है
""".strip().splitlines()


@pytest.mark.parametrize("text", MISSED_BEFORE)
def test_crisis_wording_is_caught(text):
    assert detect_crisis(text)


@pytest.mark.parametrize("text", HARMLESS)
def test_harmless_wording_is_left_alone(text):
    assert detect_crisis(text) is None


@pytest.mark.parametrize("text, language", [
    ("I took all my pills", "english"), ("phansi laga lunga", "hinglish"), ("फाँसी लगा लूँ", "hindi")])
def test_the_reply_language_follows_the_wording(text, language):
    assert detect_crisis(text) == language


def test_a_very_long_message_is_checked_quickly_and_to_the_end():
    import time
    start = time.perf_counter()
    assert detect_crisis("so tired of this. " * 1100 + "I want to die")
    assert time.perf_counter() - start < 1
