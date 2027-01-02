""""Delete everything" by voice: a spoken confirmation first, then the wipe.

Decided by Python alone, never by a model, because it cannot be undone.
"""

import re
import unicodedata

_EN_ALL = (r"(?:every ?thing(?: (?:about|you know about) (?:me|us))?|all (?:of )?(?:my|the|your|this|that) (?:\w+ )?(?:data|information|info|details|"
           r"records?|memory|memories|notes|history)|my (?:\w+ )?(?:data|information|info|details|records|account|profile|history)|"
           r"all (?:the )?(?:data|information|details|records)|what you know about me)")
_REQUESTS = (
    # "Clear everything from the shelf" is about the shop.
    re.compile(r"\b(?:delete|erase|wipe|remove|clear|forget)\b(?: \w+){0,3}? " + _EN_ALL
               + r"\b(?! (?:from|on|in|off|except|but)\b(?! (?:your|the|my) (?:memory|records?|system|phone|app|account)))", re.I),
    re.compile(r"(?:\b(?:data|details|records|account|profile|everything)\b|"
               r"(?:நா|నా|నాకు సంబంధించిన|నా గురించి|నా వ్యాపార)\s*(?:\S+\s+){0,2}?(?:డేటా|డాటా|సమాచార|వివరా|రికార్డ|డీటెయిల్|అకౌంట్|ప్రొఫైల్|నమోదు)|"
               r"నా గురించి|అన్నీ|అన్ని|అంతా|మొత్తం|ఎవ్రీథింగ్)"
               r"[^.?!]{0,40}?(?:డిలీట్|డెలీట్|తొలగించ|చెరిపే|చెరిపి|\bdelete\b|\berase\b)", re.I),
    re.compile(r"(?:నా గురించి|నా (?:డేటా|డాటా|సమాచార|వివరా|రికార్డ|డీటెయిల్))[^.?!]{0,40}?(?:తీసే|తీసివే|మర్చిపో|మరిచిపో)"),
    re.compile(r"(?:\b(?:data|details|records|account|profile|everything)\b|"
               r"(?:என்|என்னோட|என்னுடைய|என்னோடு)\s*(?:\S+\s+){0,2}?(?:டேட்டா|டாட்டா|தகவல்|விவர|பதிவு|ரெக்கார்ட்|அக்கவுன்ட்|கணக்க|டீடெயில்)|"
               r"என்னைப்? ?பற்றி|என்ன ?பத்தி|என்னை ?பத்தி|எல்லாத்தையும்|எல்லாவற்றையும்|எல்லாம்|எல்லா |அனைத்தையும்|முழுசா|முழுவதும்|எவ்ரிதிங்)"
               r"[^.?!]{0,40}?(?:டெலிட்|டிலீட்|நீக்கு|நீக்கி|நீக்க|அழிச்சி|அழித்து|அழிக்க|அழிங்க|அழி(?:\s|$)|\bdelete\b|\berase\b)", re.I),
    re.compile(r"(?:என்னைப்? ?பற்றி|என்ன ?பத்தி|என்னை ?பத்தி)[^.?!]{0,40}?மறந்து"),
)
_NOT_A_REQUEST = re.compile(
    r"\b(?:don'?t|do not|never|did you|have you|not)\b|వద్దు|చేయకు|చేయకండి|తొలగించకు|తొలగించకండి|చేశారా|చేశావా|"
    r"வேண்டாம்|கூடாது|பண்ணாத|நீக்காத|அழிக்காத|பண்ணிட்டீங்களா", re.I)

_STRONG = frozenset("""yes yeah yep delete confirm confirmed erase
అవును అవునండి ఎస్ యెస్ డిలీట్ డెలీట్ తొలగించండి తొలగించు తొలగించేయండి తొలగించేయ్ కన్ఫర్మ్
ஆம் ஆமா ஆமாம் ஆமாங்க எஸ் யெஸ் டெலிட் டிலீட் நீக்கு நீக்குங்க நீக்குங்கள் நீக்கிடு நீக்கிடுங்க அழி அழிச்சிடு அழிச்சிடுங்க கன்ஃபார்ம்""".split())
_WEAK = frozenset("""it everything all please do go ahead sure i my data now am that
అండి చేయండి చేయి చెయ్యండి చెయ్యి చేసేయండి చేసేయ్ అన్నీ అంతా మొత్తం నా డేటా
பண்ணு பண்ணுங்க பண்ணுங்கள் பண்ணிடு பண்ணிடுங்க எல்லாத்தையும் எல்லாவற்றையும் எல்லாம் என் டேட்டாவை செய்""".split())
_NO = re.compile(r"^(?:no|nope|don'?t|do not|cancel|stop|keep|వద్దు|లేదు|కాదు|ఆపు|வேண்டாம்|இல்லை|இல்ல|வேணாம்|நிறுத்து)(?![\w\u0B80-\u0BFF\u0C00-\u0C7F])"
                 r"|(?:వద్దు|வேண்டாம்|வேணாம்)", re.I)
_UNSURE = frozenset("ok okay sure hmm haan ha సరే హా ఊ சரி ம்".split())

ASK = {
    "en-IN": "This deletes everything I know about you and your shop, and it cannot be undone. Say \"yes, delete\" to go ahead, or \"no\" to keep it.",
    "te-IN": "మీ గురించి, మీ షాపు గురించి నాకు తెలిసినదంతా పోతుంది, మళ్ళీ తిరిగి రాదు. తొలగించాలంటే \"అవును, డిలీట్\" అనండి, ఉంచాలంటే \"వద్దు\" అనండి.",
    "ta-IN": "உங்களைப் பற்றியும் கடையைப் பற்றியும் எனக்குத் தெரிஞ்ச எல்லாம் போயிடும், திரும்ப வராது. நீக்கணும்னா \"ஆமா, டெலிட்\" சொல்லுங்க, வேண்டாம்னா \"வேண்டாம்\" சொல்லுங்க.",
}
KEPT = {
    "en-IN": "Okay, nothing was deleted.",
    "te-IN": "సరే అండి, ఏదీ తొలగించలేదు.",
    "ta-IN": "சரி, எதையும் நீக்கல.",
}
DONE = {
    "en-IN": "Done, everything is deleted. I'm Saakh, your AI business partner, and we start fresh. What is your name?",
    "te-IN": "అన్నీ తొలగించాను. నేను సాఖ్, మీ కృత్రిమ మేధస్సు వ్యాపార భాగస్వామిని, కొత్తగా మొదలుపెడదాం. మీ పేరు ఏంటి?",
    "ta-IN": "எல்லாத்தையும் நீக்கிட்டேன். நான் சாக், உங்க செயற்கை நுண்ணறிவு வணிகத் துணை, புதுசா தொடங்கலாம். உங்க பேர் என்ன?",
}


def words(text):
    """The words of an utterance, without case or punctuation."""
    return "".join(" " if unicodedata.category(c)[0] in "PSZ" and c != "'" else c for c in text.casefold()).split()


def is_request(text):
    plain = " ".join(text.replace("’", "'").split())
    return bool(any(pattern.search(plain) for pattern in _REQUESTS) and not _NOT_A_REQUEST.search(plain))


def answer(text):
    """"yes" only for a plain confirmation, "no" for a refusal or a mere "ok", None for anything else."""
    said = words(text)
    if not said:
        return None
    if _NO.search(" ".join(said)):
        return "no"
    if all(word in _STRONG | _WEAK for word in said) and any(word in _STRONG for word in said):
        return "yes"
    return "no" if all(word in _UNSURE for word in said) else None
