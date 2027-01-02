"""Saakh never advises on household savings. Decided here, by Python, both for what is asked and for what is said."""

import re

from app import planner

_INSTRUMENTS = ("fixed deposit", "recurring deposit", "mutual fund", "chit fund", "invest in gold",
                "ఫిక్స్డ్ డిపాజిట్", "ఫిక్స్‌డ్ డిపాజిట్", "మ్యూచువల్ ఫండ్", "చిట్ ఫండ్", "చిట్‌ఫండ్",
                "ஃபிக்ஸட் டெபாசிட்", "மியூச்சுவல் ஃபண்ட்", "சிட் ஃபண்ட்")
# A reply with any of these is never spoken.
TERMS = (*[term for terms in planner._HOUSEHOLD_TERMS.values() for term in terms],
         "family money", "household money", "home savings", "family funds",
         "குடும்பப் பணம்", "வீட்டுப் பணம்", "కుటుంబ డబ్బు", "ఇంటి డబ్బు", *_INSTRUMENTS)
REPLY = {
    "en-IN": "That is your personal money, so I will stay out of it. I can help with the shop side of it.",
    "ta-IN": "அது உங்கள் சொந்தப் பணம், அதில் நான் கருத்து சொல்ல மாட்டேன். கடை விஷயத்தில் உதவுகிறேன்.",
    "te-IN": "అది మీ సొంత డబ్బు, అందులో నేను సలహా ఇవ్వను. షాపు విషయంలో సహాయం చేస్తాను.",
}

_TOPIC = re.compile(
    r"\b(?:household|family|personal|home) (?:savings?|budget|finances|investments?)\b(?! (?:pack|offer|combo|box))|"
    r"\bsav(?:e|ing) (?:some |more )?(?:money )?(?:at home\b|for (?:my |our |the )?(?:home|house|family|daughter|son|children|kids|wedding|marriage)\b)|"
    r"(?:ఇంటి|కుటుంబ|ఫ్యామిలీ|ఫ్యామిలి|పర్సనల్|వ్యక్తిగత) ?(?:పొదుపు|సేవింగ్స్|బడ్జెట్)|బంగారంలో (?:పెట్టుబడి|ఇన్వెస్ట్)|"
    r"(?:குடும்ப|வீட்டு|ஃபேமிலி|பர்சனல்|தனிப்பட்ட)[சப்]* ?(?:சேமிப்|சேவிங்ஸ்|பட்ஜெட்)|தங்கத்தில் (?:முதலீடு|இன்வெஸ்ட்)|"
    + "|".join(re.escape(term.replace("\u200c", "")) for term in _INSTRUMENTS), re.I)
_ASKS = re.compile(
    r"\?|\b(?:should|shall|can|could|where|how|which|what|better|worth|advice|advise|suggest|tell me|help me)\b|"
    r"ఎంత|ఎక్కడ|ఎలా|ఏది|మంచిది|సలహా|చెప్ప|(?:పెట్ట|వేయ|చేయ|వాడ|తీయ)(?:ాలి|ాలా|నా|చ్చా|మంటా)|"
    r"எவ்வளவு|எங்க|எப்படி|எது|நல்லது|நல்லதா|ஆலோசனை|சொல்லு|லாமா|ணுமா|வேண்டுமா", re.I)
# "I have family savings of 2 lakh, what shop can I start?" is a question about a business.
_STARTING = re.compile(r"\b(?:start|open|begin|launch)\b|మొదలు|ప్రారంభ|స్టార్ట్|தொடங்க|ஆரம்பி|ஸ்டார்ட்", re.I)


def asks(text):
    """Whether the owner wants advice on household savings. Mentioning them is not a question."""
    plain = " ".join(text.replace("\u200c", "").split())
    return bool(_TOPIC.search(plain) and _ASKS.search(plain) and not _STARTING.search(plain))


def mentioned(text):
    folded = text.casefold()
    return any(term in folded for term in TERMS)
