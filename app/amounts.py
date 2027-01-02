"""Money and quantities as people say them: 5 lakhs, ₹1,50,000, 60 వేలు, ஐந்து லட்சம்."""

from decimal import Decimal
import re

_SCALES = (
    (10_000_000, r"crores?\b|కోట్\w*|కోటి\w*|கோடி\w*"),
    (100_000, r"(?:lakhs?|lacs?)\b|లక్ష\w*|లక్షల\w*|லட்ச\w*|இலட்ச\w*"),
    (1_000, r"thousands?\b|k\b|వేల\w*|వెయ్యి\w*|ஆயிர\w*"),
)
_WORDS = {word: value for value, words in {
    1: "one a ఒక ఒకటి ஒரு ஒன்று", 2: "two రెండు இரண்டு ரெண்டு", 3: "three మూడు மூன்று மூணு",
    4: "four నాలుగు நான்கு நாலு", 5: "five ఐదు அஞ்சு ஐந்து", 6: "six ఆరు ஆறு", 7: "seven ఏడు ஏழு",
    8: "eight ఎనిమిది எட்டு", 9: "nine తొమ్మిది ஒன்பது", 10: "ten పది பத்து", 15: "fifteen పదిహేను பதினைந்து",
    20: "twenty ఇరవై இருபது", 25: "twentyfive పాతిక", 30: "thirty ముప్పై முப்பது", 40: "forty నలభై நாற்பது",
    50: "fifty యాభై ஐம்பது",
}.items() for word in words.split()}
# Indic vowel signs are not word characters for Python, so the script blocks are listed.
_LETTER = r"[\w\u0B80-\u0BFF\u0C00-\u0C7F]"
_SCALE = "(?:" + "|".join(f"(?P<s{i}>{pattern})" for i, (_, pattern) in enumerate(_SCALES)).replace(
    r"\w*", _LETTER + "*") + ")"
_DIGITS = r"\d{1,3}(?:[, \u00a0\u202f]\d{2,3})*[, \u00a0\u202f]\d{3}(?!\d)|\d+"
_AMOUNT = re.compile(rf"(?<![\d.])(?P<n>(?:{_DIGITS})(?:\.\d+)?)(?:\s*{_SCALE})?", re.I)
_SPOKEN = re.compile(rf"(?<!{_LETTER})(?P<n>{'|'.join(sorted(map(re.escape, _WORDS), key=len, reverse=True))})"
                     rf"\s+{_SCALE}", re.I)
# "లక్ష రూపాయలు" is one lakh, when no number stands before it.
_ALONE = re.compile(rf"(?<!{_LETTER})(?<!\d )(?<!\d)(లక్ష|కోటి|వెయ్యి|லட்சம்|கோடி|ஆயிரம்)(?!{_LETTER})")
_ALONE_VALUES = {"లక్ష": 100_000, "லட்சம்": 100_000, "కోటి": 10_000_000, "கோடி": 10_000_000,
                 "వెయ్యి": 1_000, "ஆயிரம்": 1_000}
_RANGE = re.compile(r"\s*(?:-|–|—|to|or|నుంచి|నుండి|முதல்)\s*(?:₹|rs\.?)?\s*", re.I)

_COUNT = re.compile(rf"(?<!{_LETTER})(?:{'|'.join(sorted(map(re.escape, _WORDS), key=len, reverse=True))})(?![A-Za-z])", re.I)


def _scale(match):
    return next((Decimal(value) for i, (value, _) in enumerate(_SCALES) if match.group(f"s{i}")), Decimal(1))


_PERCENT = re.compile(rf"(?P<n>\d+(?:\.\d+)?|{'|'.join(sorted(map(re.escape, _WORDS), key=len, reverse=True))})\s*"
                      r"(?:%|per\s?cent|percentage|சதவீத|சதவிகித|சதம்|பர்சென்ட்|பெர்சென்ட்|శాతం|శాత|పర్సెంట్|పర్సంట్)", re.I)


def percents(text):
    """Percentages that were said, such as the 15 in "about 15% margin"."""
    return {Decimal(_WORDS.get(match["n"].casefold(), match["n"])) for match in _PERCENT.finditer(str(text))}


def counts(text):
    """Small numbers that were said in words, such as the 2 in "every two weeks"."""
    return {Decimal(_WORDS[match.group().casefold()]) for match in _COUNT.finditer(str(text))
            if match.group().casefold() != "a"}


def amounts(text):
    """Every amount in the text at its full size. In "3 to 5 lakhs" the 3 also means 3 lakhs."""
    text = str(text)
    found = {Decimal(_WORDS[m.group("n").casefold()]) * _scale(m) for m in _SPOKEN.finditer(text)}
    spoken = [match.end() for match in _SPOKEN.finditer(text)]
    found.update(Decimal(_ALONE_VALUES[m.group()]) for m in _ALONE.finditer(text) if m.end() not in spoken)
    matches = list(_AMOUNT.finditer(text))
    for index, match in enumerate(matches):
        value, scale = Decimal(re.sub(r"[^\d.]", "", match.group("n"))), _scale(match)
        found.add(value * scale)
        if scale == 1 and value < 100 and index + 1 < len(matches):
            following = matches[index + 1]
            if _RANGE.fullmatch(text[match.end():following.start()]):
                found.add(value * _scale(following))
    return {value.normalize() for value in found}
