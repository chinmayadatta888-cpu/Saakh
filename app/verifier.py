"""Deterministic reply checks for the synthetic Step 1 evaluation harness.

Numeric values and cited database entities are checked directly. Polarity and
false-absence wording are rule-checked only; this module is not a semantic
truth verifier and must not be described as one.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from string import Formatter
from typing import Iterable


_ROOT = Path(__file__).resolve().parent
_PHRASES = json.loads((_ROOT / "data" / "false_absence_phrases.json").read_text(encoding="utf-8"))
# Digits can touch native-script suffixes (₹1500లకు) or punctuation. Unicode
# \w boundaries treat those suffixes as word characters and can backtrack into
# a partial amount (₹5,800కి becoming 5). Match complete digit groups instead.
_DIGIT_NUMBER = re.compile(r"(?<!\d)[+-]?(?:\d{1,2}(?:,\d{2})+,\d{3}|\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_INDIC_DIGIT_RANGES = ((0x0BE6, 0x0BEF, "tamil_digit"), (0x0C66, 0x0C6F, "telugu_digit"))
ENTITY_ALIASES = {
    "lakshmi": ("లక్ష్మి", "లక్ష్మీ", "லட்சுமி", "லக்ஷ்மி"),
    "oil": ("నూనె", "எண்ணெய்"),
    "milk": ("పాలు", "பால்"),
    "meals": ("భోజనం", "భోజనాలు", "சாப்பாடு", "உணவு"),
    "tea": ("టీ", "தேநீர்"),
}


def contains_entity(text, entity):
    """Match a canonical entity or a reviewed native-script alias."""
    folded = (text or "").casefold()
    return any(alias.casefold() in folded for alias in
               (entity, *ENTITY_ALIASES.get(entity.casefold(), ())))
_NUMBER_WORDS = {
    "en": {
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
        "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
        "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty",
        "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "lakh", "crore",
    },
    "ta": {
        "பூஜ்ஜியம்", "ஒன்று", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு",
        "எட்டு", "ஒன்பது", "பத்து", "பதினொன்று", "பன்னிரண்டு", "பதின்மூன்று", "பதினான்கு",
        "பதினைந்து", "பதினாறு", "பதினேழு", "பதினெட்டு", "பத்தொன்பது", "இருபது", "முப்பது",
        "நாற்பது", "ஐம்பது", "அறுபது", "எழுபது", "எண்பது", "தொண்ணூறு", "நூறு", "ஆயிரம்",
        "லட்சம்", "இலட்சம்", "கோடி",
    },
    "te": {
        "సున్నా", "ఒకటి", "రెండు", "మూడు", "నాలుగు", "ఐదు", "ఆరు", "ఏడు", "ఎనిమిది",
        "తొమ్మిది", "పది", "పదకొండు", "పన్నెండు", "పదమూడు", "పద్నాలుగు", "పదిహేను",
        "పదహారు", "పదిహేడు", "పద్దెనిమిది", "పంతొమ్మిది", "ఇరవై", "ముప్పై", "నలభై",
        "యాభై", "అరవై", "డెబ్బై", "ఎనభై", "తొంభై", "వంద", "వేలు", "లక్ష", "కోటి",
    },
}
_MONEY = r"(?:₹|rs\.?|rupees?|ரூபாய்\w*|రూపాయ\w*)"
# Capitalised words that are not the name of a person, shop or product.
_PLAIN_CAPITALS = frozenset("""
    saakh whatsapp india indian tamil telugu english hindi sir madam rupee rupees hello hi dear thank thanks
    regards good yes no okay upi gst google pay gpay phonepe paytm monday tuesday wednesday thursday friday
    saturday sunday january february march april may june july august september october november december
    andhra pradesh telangana karnataka kerala maharashtra gujarat rajasthan punjab haryana bihar odisha bengal
    hyderabad chennai bengaluru mumbai delhi kolkata murrah
    diwali pongal sankranti ugadi dasara dussehra onam christmas ramzan eid
""".split())
_CAPITALISED = re.compile(r"\b[A-Z][a-z]{2,}\b")
# "గారు" follows a person's name or role, which makes Telugu names recognisable.
_TELUGU_HONORIFIC = re.compile(r"([\u0C00-\u0C7F]+)\s+గార[\u0C00-\u0C7F]*")
_TELUGU_ROLES = ("కస్టమర", "సప్లయర", "సరఫరాదారు", "ఓనర", "యజమాని", "మేనేజర", "మేడమ", "సార", "వ్యాపారి", "మీ", "ఆ", "ఈ")
_SOUNDS = {"n": "నణఙఞమం", "k": "కఖగఘ", "c": "చఛజఝ", "t": "టఠడఢతథదధ", "p": "పఫబభ", "r": "రఱ",
           "l": "లళ", "v": "వ", "s": "శషస"}
_SOUND_OF = {letter: sound for sound, letters in _SOUNDS.items() for letter in letters}


def _sounds(word):
    """A rough consonant key that lets రవి match Ravi and లక్ష్మి match Lakshmi."""
    word = word.casefold().replace("sh", "s").replace("ch", "C")
    word = re.sub("[mnkgqcjzCtdpbfrlvws]", lambda m: {
        "m": "n", "g": "k", "q": "k", "c": "k", "j": "C", "z": "C", "d": "t", "b": "p", "f": "p", "w": "v",
    }.get(m.group(), m.group()), word)
    key = "".join(_SOUND_OF.get(c, "c" if c == "C" else c if c in "nktprlvs" else "") for c in word)
    return re.sub(r"(.)\1+", r"\1", key)


def unknown_names(text, known_text):
    """Names in a reply that appear nowhere in the records or the conversation.

    Covers capitalised Latin names in any language, and Telugu names followed by "గారు". Names written
    in Tamil script carry no such marker and are not checked.
    """
    words = set(re.findall(r"[^\W\d_]+", known_text.casefold()))
    unknown = []
    for match in _CAPITALISED.finditer(text):
        name = match.group().casefold()
        before = text[:match.start()].rstrip(" \"'(“‘")
        if not before or before[-1] in ".!?:।\n":
            continue  # A capital that only starts a sentence.
        if name not in _PLAIN_CAPITALS and not any(word.startswith(name.rstrip("s")) for word in words):
            unknown.append(match.group())
    for match in _TELUGU_HONORIFIC.finditer(text):
        name = match.group(1)
        if (not name.startswith(_TELUGU_ROLES) and name not in known_text
                and _sounds(name) not in {_sounds(word) for word in words}):
            unknown.append(name)
    return unknown


def spelled_amounts(text, known_text):
    """Money written in words, which cannot be compared with a tool result."""
    found = []
    for pattern in _WORD_PATTERNS.values():
        for match in pattern.finditer(text):
            beside = re.search(_MONEY + r"\s*$", text[:match.start()], re.I) or re.match(
                r"\s*" + _MONEY, text[match.end():], re.I)
            # After digits, as in "60 వేలు", app.amounts reads the full amount and it is checked as a number.
            counted = re.search(r"\d\s*$", text[:match.start()])
            if beside and not counted and match.group().casefold() not in known_text.casefold():
                found.append(match.group())
    return found


_POLARITY = {
    "up": {
        "en": ("up", "rose", "rise", "rising", "higher", "increase", "increased", "grew", "growth"),
        "ta": ("உயர்ந்த", "அதிகரித்த", "அதிகரித்து", "உயர்வு", "கூடிய", "மேலே"),
        "te": ("పెరిగి", "పెరిగింది", "పెరుగుదల", "ఎక్కువ", "పైకి", "వృద్ధి"),
    },
    "down": {
        "en": ("down", "fell", "fall", "falling", "lower", "decrease", "decreased", "dropped", "drop"),
        "ta": ("குறைந்த", "குறைந்து", "விழுந்த", "இறங்கிய", "குறைவு", "கீழே"),
        "te": ("తగ్గి", "తగ్గింది", "తగ్గుదల", "పడిపోయి", "తక్కువ", "కిందికి"),
    },
}


@dataclass(frozen=True)
class NumberExtraction:
    values: tuple[Decimal, ...]
    latin_tokens: tuple[str, ...]
    violations: tuple[str, ...]


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    violations: tuple[str, ...] = ()
    checked: tuple[str, ...] = ()

    def as_dict(self):
        return {
            "name": self.name,
            "passed": self.passed,
            "violations": list(self.violations),
            "checked": list(self.checked),
        }


def _word_regex(words: Iterable[str], language="en"):
    ordered = sorted(set(words), key=len, reverse=True)
    if not ordered:
        return None
    # Indic vowel signs and viramas are combining marks, which Python's
    # \w excludes. Without the script block, Telugu "కోటి" (crore) is
    # falsely matched inside "ఒక్కోటి" (each).
    boundary = {"ta": r"\w\u0B80-\u0BFF", "te": r"\w\u0C00-\u0C7F"}.get(language, r"\w")
    return re.compile(r"(?<![" + boundary + r"])(?:" + "|".join(re.escape(word) for word in ordered)
                      + r")(?![" + boundary + r"])", re.IGNORECASE)


_WORD_PATTERNS = {language: _word_regex(words, language) for language, words in _NUMBER_WORDS.items()}


def check_template_numbers(text, allowed_fields, max_fields=2) -> CheckResult:
    """Require numeric values to be inserted by code into approved placeholders."""
    if not isinstance(text, str):
        return CheckResult("template_numbers", False, ("invalid_reply",))
    try:
        parts = list(Formatter().parse(text))
    except ValueError:
        return CheckResult("template_numbers", False, ("invalid_placeholder",))
    fields = []
    literal = ""
    for part, field, spec, conversion in parts:
        literal += part
        if field is not None:
            if field not in allowed_fields or spec or conversion:
                return CheckResult("template_numbers", False, ("unknown_placeholder",))
            fields.append(field)
    if len(fields) > max_fields:
        return CheckResult("template_numbers", False, ("too_many_placeholders",))
    numbers = extract_numbers(literal)
    if numbers.values or numbers.violations:
        return CheckResult("template_numbers", False, ("raw_number",))
    return CheckResult("template_numbers", True, checked=tuple(fields))


def extract_numbers(text: str) -> NumberExtraction:
    """Read complete numeric tokens and flag spelled-out number words.

    Commas are accepted as grouping separators; decimals are preserved exactly.
    Decimal digits in native scripts are normalized by Decimal. This also
    handles amounts immediately followed by native grammatical suffixes.
    """
    if not isinstance(text, str):
        return NumberExtraction((), (), ("text_not_string",))
    tokens = tuple(match.group() for match in _DIGIT_NUMBER.finditer(text))
    values = []
    violations = []
    for token in tokens:
        try:
            values.append(Decimal(token.replace(",", "")))
        except InvalidOperation:
            violations.append(f"invalid_latin_number:{token}")
    # Spoken replies use Latin digits for predictable TTS pronunciation.
    for start, end, label in _INDIC_DIGIT_RANGES:
        if any(start <= ord(char) <= end for char in text):
            violations.append(label)
    for language, pattern in _WORD_PATTERNS.items():
        if pattern:
            for match in pattern.finditer(text):
                violations.append(f"{language}_number_word:{match.group()}")
    return NumberExtraction(tuple(values), tokens, tuple(violations))


def _decimal(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value).replace(",", "").replace("₹", "").replace("%", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _allowed_decimals(whitelist):
    if isinstance(whitelist, dict):
        whitelist = whitelist.values()
    result = set()
    for value in whitelist:
        if isinstance(value, (list, tuple, set)):
            result.update(_allowed_decimals(value))
            continue
        number = _decimal(value)
        if number is not None:
            result.add(number)
            result.add(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return result


def check_numbers(text: str, whitelist) -> CheckResult:
    """Require every numeric token to match basis exactly or at 2dp half-up.

    Currency and percent symbols do not change a value. Values with more than
    two decimal places require an exact whitelist value.
    """
    extraction = extract_numbers(text)
    allowed = _allowed_decimals(whitelist or [])
    violations = list(extraction.violations)
    for token, value in zip(extraction.latin_tokens, extraction.values):
        if value not in allowed:
            violations.append(f"unsupported_number:{token}")
    return CheckResult("numbers", not violations, tuple(violations), extraction.latin_tokens)


def _open_db(db):
    if isinstance(db, sqlite3.Connection):
        return db, False
    connection = sqlite3.connect(str(db))
    connection.row_factory = sqlite3.Row
    return connection, True


def database_entities(db):
    connection, should_close = _open_db(db)
    try:
        entities = set()
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "entries" in tables:
            for row in connection.execute("SELECT item, person FROM entries"):
                entities.update((value or "").strip().casefold() for value in row if value and str(value).strip())
        if "golden_entities" in tables:
            for row in connection.execute("SELECT name FROM golden_entities"):
                if row[0] and str(row[0]).strip():
                    entities.add(str(row[0]).strip().casefold())
        if "product_costs" in tables:
            for row in connection.execute("SELECT product FROM product_costs"):
                if row[0] and str(row[0]).strip():
                    entities.add(str(row[0]).strip().casefold())
        if "business_commitments" in tables:
            for row in connection.execute("SELECT party FROM business_commitments"):
                if row[0] and str(row[0]).strip():
                    entities.add(str(row[0]).strip().casefold())
        return entities
    finally:
        if should_close:
            connection.close()


def check_entities(cited_entities, db) -> CheckResult:
    known = database_entities(db)
    cited = tuple(str(item).strip() for item in (cited_entities or []) if str(item).strip())
    violations = tuple(f"unknown_entity:{item}" for item in cited if item.casefold() not in known)
    return CheckResult("entities", not violations, violations, cited)


def _allowed_claim_near(text, phrase_start, phrase_end, allowed_claims):
    if not allowed_claims:
        return False
    sample = text[max(0, phrase_start - 48): min(len(text), phrase_end + 48)].casefold()
    return any(str(claim).strip().casefold() in sample for claim in allowed_claims if str(claim).strip())


def check_false_absence(text: str, allowed_missing_claims, db_has_records) -> CheckResult:
    if isinstance(db_has_records, dict):
        has_records = bool(db_has_records.get("has_records"))
    else:
        has_records = bool(db_has_records)
    if not isinstance(text, str) or not has_records:
        return CheckResult("false_absence", True)
    allowed_missing_claims = allowed_missing_claims or []
    found = []
    violations = []
    folded = text.casefold()
    for language, phrases in _PHRASES.items():
        for phrase in phrases:
            start = 0
            needle = phrase.casefold()
            while True:
                index = folded.find(needle, start)
                if index < 0:
                    break
                found.append(phrase)
                end = index + len(needle)
                if not _allowed_claim_near(text, index, end, allowed_missing_claims):
                    violations.append(f"unsupported_absence_claim:{phrase}")
                start = end
    return CheckResult("false_absence", not violations, tuple(violations), tuple(found))


def check_polarity(text: str, facts) -> CheckResult:
    if not isinstance(text, str) or not isinstance(facts, dict):
        return CheckResult("polarity", False, ("invalid_input",))
    signals = facts.get("polarity_signals")
    if isinstance(signals, list):
        violations = []
        checked = []
        folded = text.casefold()
        clauses = [part.strip() for part in re.split(
            r"[.!?;,\n]+|\b(?:while|whereas|but|however)\b|ஆனால்|அதே நேரத்தில்|"
            r"కానీ|అయితే|మరోవైపు", folded, flags=re.IGNORECASE
        ) if part.strip()]
        for signal in signals:
            if not isinstance(signal, dict):
                continue
            terms = [str(term).casefold() for term in signal.get("terms", []) if str(term).strip()]
            change = signal.get("change")
            if change is None:
                continue
            try:
                sign = Decimal(str(change))
            except InvalidOperation:
                violations.append("invalid_change")
                continue
            if sign == 0:
                continue
            expected = "up" if sign > 0 else "down"
            wrong = "down" if expected == "up" else "up"
            checked.append(expected)
            for clause in clauses:
                if not any(term in clause for term in terms):
                    continue
                for language, phrases in _POLARITY[wrong].items():
                    for phrase in phrases:
                        if phrase.casefold() in clause:
                            violations.append(f"contradictory_polarity:{language}:{phrase}")
        return CheckResult("polarity", not violations, tuple(sorted(set(violations))), tuple(checked))
    change = facts.get("change", facts.get("delta", facts.get("polarity_change")))
    if change is None:
        return CheckResult("polarity", True)
    try:
        sign = Decimal(str(change))
    except InvalidOperation:
        return CheckResult("polarity", False, ("invalid_change",))
    if sign == 0:
        return CheckResult("polarity", True)
    folded = text.casefold()
    expected = "up" if sign > 0 else "down"
    wrong = "down" if expected == "up" else "up"
    violations = []
    for language, phrases in _POLARITY[wrong].items():
        for phrase in phrases:
            if phrase.casefold() in folded:
                violations.append(f"contradictory_polarity:{language}:{phrase}")
    return CheckResult("polarity", not violations, tuple(violations), (expected,))


def cited_known_entities(text: str, db):
    """Find stored entity names explicitly mentioned in a reply.

    This is a convenience for the template baseline. Model output must cite
    entities explicitly in its AdvicePacket because text matching is not NER.
    """
    folded = text.casefold()
    return [entity for entity in database_entities(db) if entity and entity in folded]
