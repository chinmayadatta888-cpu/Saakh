"""Names and forms of address: how they are heard, written in each script, and put into a sentence."""

import re
import unicodedata

INDIAN = re.compile("[\u0B80-\u0BFF\u0C00-\u0C7F]")
_TAMIL, _TELUGU = re.compile("[\u0B80-\u0BFF]"), re.compile("[\u0C00-\u0C7F]")
_WORD = r"[A-Za-z\u0B80-\u0BFF\u0C00-\u0C7F][A-Za-z'\u0B80-\u0BFF\u0C00-\u0C7F]*"
_END = r"(?![A-Za-z\u0B80-\u0BFF\u0C00-\u0C7F])"

# How each form of address is heard, and how it is written in a reply.
HEARD = {
    "sir": "sir sar సర్ సార్ సారు சார் சர் ஸார்",
    "garu": "garu gaaru గారు గారూ గారి காரு",
    "anna": "anna annaa అన్న అన్నా అన్నయ్య அண்ணா அண்ணே அண்ணன் அன்னா",
    "akka": "akka akkaa అక్క అక్కా அக்கா",
}
CUSTOM = {
    "madam": "madam ma'am maam mam medam మేడమ్ మేడం మాడమ్ மேடம் மேடம",
    "boss": "boss బాస్ பாஸ்", "bro": "bro బ్రో ப்ரோ", "brother": "brother బ్రదర్ பிரதர்",
    "sister": "sister సిస్టర్ சிஸ்டர்", "bhai": "bhai భాయ్ பாய்", "thambi": "thambi tammudu తమ్ముడు தம்பி",
    "amma": "amma అమ్మ అమ్మా அம்மா", "ayya": "ayya అయ్యా ఐయా அய்யா ஐயா", "didi": "didi దీదీ தீதி",
    "uncle": "uncle అంకుల్ அங்கிள்", "aunty": "aunty auntie ఆంటీ ஆன்ட்டி", "thalaiva": "thalaiva తలైవా தலைவா",
}
_KEY_OF = {word: key for forms in (HEARD, CUSTOM) for key, words in forms.items() for word in words.split()}
WRITTEN = {
    "sir": ("sir", "சார்", "సార్"), "garu": ("garu", "காரு", "గారు"), "anna": ("anna", "அண்ணா", "అన్నా"),
    "akka": ("akka", "அக்கா", "అక్కా"), "madam": ("madam", "மேடம்", "మేడమ్"), "boss": ("boss", "பாஸ்", "బాస్"),
    "bro": ("bro", "ப்ரோ", "బ్రో"), "brother": ("brother", "பிரதர்", "బ్రదర్"), "sister": ("sister", "சிஸ்டர்", "సిస్టర్"),
    "bhai": ("bhai", "பாய்", "భాయ్"), "thambi": ("thambi", "தம்பி", "తమ్ముడు"), "amma": ("amma", "அம்மா", "అమ్మా"),
    "ayya": ("ayya", "ஐயா", "అయ్యా"), "didi": ("didi", "தீதி", "దీదీ"), "uncle": ("uncle", "அங்கிள்", "అంకుల్"),
    "aunty": ("aunty", "ஆன்ட்டி", "ఆంటీ"), "thalaiva": ("thalaiva", "தலைவா", "తలైవా"),
}
_COLUMN = {"en-IN": 0, "ta-IN": 1, "te-IN": 2}
HONORIFIC = "(?:" + "|".join(sorted((re.escape(word) for word in _KEY_OF), key=len, reverse=True)) + ")"
SAAKH = {"en-IN": "Saakh", "ta-IN": "சாக்", "te-IN": "సాఖ్"}
_SAAKH_WORD = re.compile(r"(?<![A-Za-z\u0B80-\u0BFF\u0C00-\u0C7F])(?:Saakh(?! Card)|சாக்|సాఖ్)" + _END)
_SAAKH_HEARD = {"saakh", "sakh", "saak", "sak", "sakha", "சாக்", "సాఖ్", "సాక్", "సాఖ"}


def plain(text):
    """One form for every way the same words may be written: NFC, no joiners, straight quotes, single spaces."""
    text = unicodedata.normalize("NFC", str(text)).replace("\u200c", "").replace("\u200d", "").replace("’", "'")
    return " ".join(text.split())


def address_key(word):
    """sir, garu, anna, akka or a known custom form for a spoken word, else None."""
    return _KEY_OF.get(word.casefold().strip(".,!?\"'“”"))


def is_saakh(name):
    return name.casefold() in _SAAKH_HEARD


def valid(name):
    """A name of 1 to 3 words, letters only. Nothing else may reach the prompt or a reply as a name."""
    return bool(re.fullmatch(rf"{_WORD}(?: {_WORD}){{0,2}}", name or "")) and 2 <= len(name) <= 30


_TE = {**dict(zip("అఆఇఈఉఊఋఎఏఐఒఓఔ", "a a i i u u ru e e ai o o au".split())),
       **dict(zip("కఖగఘఙచఛజఝఞటఠడఢణతథదధనపఫబభమయరఱలళవశషసహ",
                  "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r r l l v sh sh s h".split()))}
_TA = {**dict(zip("அஆஇஈஉஊஎஏஐஒஓஔ", "a a i i u u e e ai o o au".split())),
       **dict(zip("கஙசஞடணதநபமயரலவழளறனஜஷஸஹஶ", "k n s n d n th n p m y r l v zh l r n j sh s h sh".split()))}
_SIGNS = {**dict(zip("ాిీుూృెేైొోౌ", "a i i u u ru e e ai o o au".split())),
          **dict(zip("ாிீுூெேைொோௌ", "a i i u u e e ai o o au".split()))}
_VIRAMA = "్்"
_VOWELS = set("అఆఇఈఉఊఋఎఏఐఒఓఔஅஆஇஈஉஊஎஏஐஒஓஔ")


def to_latin(text):
    """A readable Latin spelling of a Telugu or Tamil name, for a call in another language."""
    def word(match):
        letters, out = match.group(), []
        for index, letter in enumerate(letters):
            after = letters[index + 1:index + 2]
            before = letters[index - 1] if index else ""
            if letter in _SIGNS:
                out.append(_SIGNS[letter])
            elif letter in "ంஂ":
                out.append("m" if not after or after in "పఫబభమ" else "n")
            elif letter in _VOWELS:
                out.append((_TE | _TA)[letter])
            elif letter in _TE or letter in _TA:
                sound = (_TE | _TA)[letter]
                if letter in "கப" and before:  # Tamil writes k/g and p/b alike. Doubled letters stay hard.
                    hard = before in _VIRAMA and letters[index - 2] == letter or after in _VIRAMA and letters[index + 2:index + 3] == letter
                    sound = sound if hard else {"க": "g", "ப": "b"}[letter]
                if letter == "ட" and (after in _VIRAMA and after or before in _VIRAMA and before and letters[index - 2] == letter):
                    sound = "t"
                out.append(sound + ("" if after and (after in _SIGNS or after in _VIRAMA) else "a"))
        result = "".join(out)
        return result[:1].upper() + result[1:]

    return re.sub("[\u0B80-\u0BFF\u0C00-\u0C7F]+", word, text)


def display(name, language):
    """The name in a script that this language's speech can say. Latin letters are fine in any of them."""
    foreign = {"en-IN": INDIAN, "ta-IN": _TELUGU, "te-IN": _TAMIL}[language]
    return to_latin(name) if name and foreign.search(name) else name


def address_word(prefs, language):
    """The chosen form of address as written in this language, or an empty string."""
    address = prefs.get("address")
    if address in (None, "none"):
        return ""
    key = prefs.get("address_custom") if address == "custom" else address
    return WRITTEN[key][_COLUMN[language]] if key in WRITTEN else display(key or "", language) or ""


def call_name(prefs, language):
    """How to speak to the owner: "Ravi anna", "Ravi", "boss", or an empty string."""
    name, word = display(prefs.get("user_name"), language) or "", address_word(prefs, language)
    return "" if word and not name and prefs["address"] == "garu" else " ".join(filter(None, (name, word)))


def assistant(prefs, language):
    return display(prefs.get("assistant_name"), language) or SAAKH[language]


def with_assistant_name(text, language, prefs):
    """Put the chosen name where the text says Saakh."""
    if not prefs.get("assistant_name"):
        return text
    return _SAAKH_WORD.sub(lambda _: assistant(prefs, language), text)


def without_unwanted_address(sentence, language, prefs):
    """Drop "sir", "anna" and the like when the owner asked for something else. Other people keep theirs."""
    if prefs.get("address") is None:
        return sentence
    wanted = address_word(prefs, language)
    words = [w for w in _KEY_OF if w != "amma" and w.casefold() != wanted.casefold() and _KEY_OF[w] != (
        prefs.get("address_custom") if prefs["address"] == "custom" else prefs["address"])]
    unwanted = "(?:" + "|".join(sorted(map(re.escape, words), key=len, reverse=True)) + ")" + _END
    name = display(prefs.get("user_name"), language)
    if name:
        sentence = re.sub(rf"(?<={re.escape(name)})\s+{unwanted}", "", sentence, flags=re.I)
    sentence = re.sub(rf",\s*{unwanted}(?=\s*[,.!?]|\s*$)", "", sentence, flags=re.I)
    opened = re.sub(rf"^{unwanted}\s*[,!]\s*", "", sentence, flags=re.I)
    return opened[:1].upper() + opened[1:] if opened != sentence else sentence
