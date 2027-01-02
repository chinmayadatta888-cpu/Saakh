"""Changing how Saakh talks: who the owner is, how to address them, Saakh's own name, length and tone.

Common ways of asking are understood here, in Python, so that they work at once and even when no model
answers. Anything else reaches the model, which has the strict update_preferences tool. Both end in
`checked`, and nothing is saved that did not pass it.
"""

from dataclasses import dataclass, field
import re

from app import live, memory, names, planner, verifier
from app.names import HONORIFIC, _END

_START = r"(?<![A-Za-z\u0B80-\u0BFF\u0C00-\u0C7F])"
_LASTING = re.compile(
    r"\b(?:from now on(?:wards)?|from today(?: onwards)?|hereafter|henceforth|always|every time)\b|"
    + _START + r"(?:ఇక ?నుంచి|ఇక ?నుండి|ఇకపై|ఇక మీదట|ఇప్పటి ?నుంచి|ఇప్పటి ?నుండి|ఈరోజు నుంచి|ఎప్పుడూ|"
    r"இனிமேல்|இனிமே|இனி|இப்போதிலிருந்து|இப்போலிருந்து|இப்ப இருந்து|இன்னைக்கு இருந்து|எப்பவும்)" + _END, re.I)
_POLITE_WORDS = re.compile(r"\b(?:please|kindly)\b|" + _START + r"(?:దయచేసి|ప్లీజ్|தயவுசெய்து|தயவு செய்து|ப்ளீஸ்)" + _END, re.I)
_X = r"([^,.!?;:\n]+)"

# A word that ends a name, or shows that there is none.
_CUT = frozenset("""from now and but because instead so when if ok okay right thanks thank today onwards hereafter going rather
i we you he she they it is was are am be my your me us the a an in on at to of for with by not no only alone itself here
he's it's i'm will would can could should do does did has have had then than that this there what who how why where which
sell selling run running own work works working live stay want need think got said say calling called speaking is
sir's fine good enough well better best nice great bad funny strange odd hard difficult easy long short same different new old
ready sure maybe back later tomorrow tonight soon again once before after until while during first last next time
whatever anything something anyone everyone nothing everything names name late busy free worried happy sad tired stuck losing making getting
అని అంటూ అనే అండి కానీ మరి మరియు ఇప్పుడు ఈరోజు నాకు నేను నా నాది మీరు మీ నువ్వు నీ నీకు మీకు నన్ను ఏంటి ఏమిటి ఏంటీ ఏమి ఏం ఎవరు ఎంత ఎలా ఎందుకు ఎప్పుడు
చెప్పు చెప్పండి చెప్తా తెలుసా తెలుసు గుర్తుందా గుర్తు కాదు లేదు ఉంది బాగుంది బాగా చాలా చాలు మాత్రం కాబట్టి ఎందుకంటే అది ఇది మార్చు మార్చుకో మార్చుకోండి పెట్టు పెట్టుకో
సరే అవును వద్దు ఏదైనా ఏమైనా కొత్త మంచి అయితే ఉండాలి ఉండనీ అను అనండి పిలువు పిలవండి
என்று என அப்படின்னு ஆனா ஆனால் இப்போ இன்னைக்கு எனக்கு நான் என் என்னோட நீங்க நீங்கள் நீ உங்க உன் என்ன என்னன்னு எவ்வளவு எப்படி யார் யாரு ஏன் எப்போ
சொல்லு சொல்லுங்க தெரியுமா தெரியும் ஞாபகம் இல்ல இல்லை இருக்கு நல்லா நல்லாருக்கு ரொம்ப தான் மட்டும் போதும் அது இது மாத்து மாத்திக்கோ வச்சுக்கோ
சரி ஆமா வேண்டாம் வேணாம் ஏதாவது புது நல்ல கூப்பிடு கூப்பிடுங்க""".split())
_CUT_START = re.compile("మార్చ|నచ్చ|బాలే|బాగ|పెట్ట|మాట్లాడ|మాట్|மாத்|மாற்ற|பிடிக்|வச்சு|நல்ல|సరే|ఓకే|சரியா|கூப்பிட")
_SOMEONE_ELSE = re.compile(r"(?:\b(?!you\b)\w+ (?:will|would|used to)|\b(?:he|she|they|people|everyone|customers?|always)) $", re.I)
_LEAD = frozenset("నన్ను என்னை என்ன as just simply only by mr mr. mrs mrs. ms dr dr. వచ్చి வந்து".split())
_NOT_NAMES = frozenset("""hello hi hey namaste vanakkam yes no okay skip nobody none nothing help stop wait
sales sale tea shop business order money profit loss price stock cash customer supplier loan credit rent salary
హలో నమస్తే నమస్కారం టీ షాపు సేల్స్ అమ్మకాలు డబ్బు లాభం నష్టం ధర వ్యాపారం
வணக்கம் ஹலோ டீ கடை வியாபாரம் விற்பனை பணம் லாபம் நஷ்டம் விலை""".split()) | planner._BUSINESS_LOANWORDS

# "Don't call me sir"
_REFUSES = (
    re.compile(r"(?:\b(?:don'?t|do not|never|stop|quit|avoid|no need to|need not|(?:don'?t|do not) (?:have|need) to|without|not)\s+(?:keep\s+)?"
               r"(?:call(?:ing)?|address(?:ing)?|say(?:ing)?|us(?:e|ing))\s+(?:me\s+|us\s+)?(?:as\s+)?(?:a\s+|the word\s+)?)" + _X, re.I),
    re.compile(rf"\b(?:no more|drop the|leave out the|skip the|cut the|enough (?:of|with) (?:the|this)|not (?:a|your)|no)\s+({HONORIFIC}){_END}", re.I),
    re.compile(rf"((?:\S+\s+)?{HONORIFIC})(?:\s*(?:అని|అంటూ|అనే|అనీ))?\s*(?:నన్ను\s*)?(?:పిలవ ?(?:వద్దు|ద్దు|కు|కండి)|పిలవొద్దు|"
               r"పిలవాల్సిన అవసరం లేదు|పిలవనవసరం లేదు|పిలువ(?:వద్దు|కు|కండి|ొద్దు)|అన ?వద్దు|అనొద్దు|అనకు|అనకండి|అనద్దు|అనడం (?:ఆపు|మానేయ)\S*|"
               r"వాడకు|వాడొద్దు|వాడకండి)", re.I),
    re.compile(rf"(?:\b(?:not comfortable with|(?:don'?t|do not) like|hate|instead of|rather than)(?: being called| it when you say| the word)?) ({HONORIFIC}){_END}", re.I),
    re.compile(rf"({HONORIFIC}) (?:అని |అంటే |అనడం )(?:\S+ )?(?:కాదు|నచ్చదు|ఇష్టం లేదు|బాగోదు|కాకుండా)", re.I),
    re.compile(rf"({HONORIFIC})(?:ன்னு|னு) (?:சொன்னா |கூப்பிட்டா |கூப்பிடுறது )(?:\S+ )?(?:பிடிக்கல|பிடிக்காது|நல்லா இல்ல)", re.I),
    re.compile(rf"((?:\S+\s+)?{HONORIFIC})[- ]?(?:ன்னு|னு|ன்னெல்லாம்|என்று|என)?\s*(?:என்னை\s*|என்ன\s*)?(?:கூப்பிடாத\S*|கூப்பிட ?(?:வேண்டாம்|வேணாம்|கூடாது)|"
               r"சொல்லாத\S*|சொல்ல ?(?:வேண்டாம்|வேணாம்)|அழைக்காத\S*|அழைக்க ?(?:வேண்டாம்|வேணாம்))", re.I),
    re.compile(r"^((?:sir|madam|సార్|సర్|మేడమ్|మేడం|சார்|மேடம்)) (?:వద్దు|வேண்டாம்|வேணாம்)", re.I),
)
# "I'm Sakhi's friend" is no renaming: each pattern names Saakh's own name.
_RENAMES = (
    re.compile(r"\byour (?:new )?name(?:'s| is| will be| should be| shall be)(?: now)? " + _X, re.I),
    re.compile(r"\b(?:change|set|make) your name (?:to |as |into )?" + _X, re.I),
    re.compile(r"\b(?:i(?:'ll| will| shall| want to| would like to|'d like to| am going to|'m going to| am)|let me|can i|may i|shall i|we'll|we will|let's) "
               r"(?:now |just )?(?:call(?:ing)?|nam(?:e|ing)) you " + _X, re.I),
    re.compile(r"\b(?:rename yourself|call yourself|you(?:'re| are| will be| shall be)(?: now)? (?:called|named)|be called|i name you|"
               r"(?:answer|respond) to(?: the name)?) (?:to |as )?" + _X, re.I),
    re.compile(_START + r"(?:నీ|మీ|నీకు|మీకు) (?:కొత్త )?(?:పేరును|పేరుని|పేరు|నేమ్|name) " + _X, re.I),
    re.compile(_START + r"(?:నిన్ను|మిమ్మల్ని) " + _X[:-1].replace("+", "+?") + r") (?:అని|అనే)(?: పేరుతో)? ?(?:పిలు|పిలవ|పిలి|అంటా|అనొచ్చా)", re.I),
    re.compile(_START + r"(?:నిన్ను|మిమ్మల్ని) " + _X[:-1].replace("+", "+?") + r") అంటా", re.I),
    re.compile(_START + r"(?:உனக்கு|உங்களுக்கு) " + _X[:-1].replace("+", "+?") + r") (?:பேரு|பேர்|பெயர்) வை", re.I),
    re.compile(_START + r"(?:నీకు|మీకు) " + _X[:-1].replace("+", "+?") + r") అని పేరు పె", re.I),
    re.compile(_START + r"(?:உன்னோட|உன்னுடைய|உன்|உங்களோட|உங்கள்|உங்க|உனக்கு|உங்களுக்கு) (?:புது )?(?:பேரை|பெயரை|பேரு|பேர்|பெயர்|நேம்|name) " + _X, re.I),
    re.compile(_START + r"(?:உன்னை|உன்ன|உங்களை|உங்கள) " + _X[:-1].replace("+", "+?") + r") (?:கூப்பிடு|கூப்பிட|அழைக்க|அழைப்ப)", re.I),
)
# The first group of patterns also means "and nothing else"; "my name is" only tells the name.
_CALLS_ME = (
    re.compile(r"\b(?:calls?|address) me " + _X, re.I),
    re.compile(r"\brefer to me as " + _X, re.I),
    re.compile(_START + r"నన్ను " + _X[:-1].replace("+", "+?") + r") (?:అని |అంటూ )?(?:పిలు|పిలవ|పిలి|అను|అనండి|అంటే)", re.I),
    re.compile(r"(?:^|[,.!?] ?)" + _X[:-1].replace("+", "+?") + r") అని (?:పిలు|పిలవ|పిలి)", re.I),
    re.compile(_START + r"(?:என்னை|என்னைய|என்ன) " + _X[:-1].replace("+", "+?") + r") (?:கூப்பிடு|கூப்பிட|அழை|சொல்லு)", re.I),
    re.compile(r"(?:^|[,.!?] ?)" + _X[:-1].replace("+", "+?") + r"(?:னு| என்று)) (?:கூப்பிடு|அழை)", re.I),
    re.compile(rf"(?:^|[,.!?] ?)((?:\S+ )?{HONORIFIC}(?:ன்னு|னு)) சொல்லு", re.I),
)
_MY_NAME = (
    re.compile(r"\bmy name(?:'s| is) " + _X, re.I),
    re.compile(r"\bi(?:'m| am) called " + _X, re.I),
    re.compile(_START + r"నా (?:పేరు|నేమ్|name) " + _X, re.I),
    re.compile(_START + r"(?:என்னோட|என்னுடைய|என்|எனக்கு) (?:பேரு|பேர்|பெயர்|நேம்|name) " + _X, re.I),
)
_JUST = re.compile(r"(?:\b(?:just|only|simply) " + _X + r")|" + _X[:-1].replace("+", "+?") + r") (?:is (?:fine|enough|okay|ok)|చాలు|మాత్రం చాలు|అనండి|అను|అనొచ్చు|போதும்|மட்டும் போதும்|சொல்லுங்க|சொல்லு)", re.I)
_I_AM = re.compile(r"^(?:(?:i'm|i am|it's|it is|this is|myself|నేను|ఇది|நான்|இது)\s+)(.+)$", re.I)
_BY_NAME = re.compile(r"\b(?:call me by (?:my )?name|use my name|just (?:use )?my name)\b|పేరు పెట్టి పిల|పేరుతో(?:నే)? పిల|பேர் சொல்லி(?:யே)? கூப்பிடு|பேரை சொல்லி கூப்பிடு", re.I)

# Talk about other people or about the shop is never about how Saakh talks.
_OTHERS = re.compile(
    r"\b(?:customers?|suppliers?|staff|helpers?|him|her|them|message|whatsapp|letter|sms|price|prices|rate|cost|stock|cash|money|should (?:i|we)|how (?:do|can) i)\b|"
    r"కస్టమర|సప్లయర|మెసేజ్|వాళ్ళ|వాడి|వాళ్ల|ఆయన|ఆవిడ|ధర|రేటు|ఖర్చు|లాభ|స్టాక్|డబ్బు|కస్టమర్|"
    r"கஸ்டமர|வாடிக்கையாள|சப்ளைய|மெசேஜ்|அவங்க|அவர்|விலை|ரேட்|செலவு|லாப|ஸ்டாக்|பணம்|பணத்", re.I)
_TE_TALK, _TA_TALK = r"[^.?!]{0,25}?(?:మాట్లాడ|చెప్ప|సమాధాన|ఆన్సర్|రిప్లై|జవాబ|బదులి", r"[^.?!]{0,25}?(?:பேச|பேசு|சொல்|பதில்|ரிப்ளை|ஆன்சர்"
_TE_NOT, _TA_NOT = r"\S*?(?:కు|కండి|వద్దు|ొద్దు|ద్దు)(?= |$|[.,!?])", r"\S*(?:ாத|ாதீங்க|ாதீங்கள்)(?= |$|[.,!?])"
_TE_SHORT = r"(?:తక్కువగా|తక్కువ|చిన్నగా|చిన్న చిన్న|చిన్న|క్లుప్తంగా|షార్ట్ ?గా|short ?గా|పొట్టిగా|సింపుల్ ?గా|రెండు ముక్కల్లో|సూటిగా)"
_TE_LONG = r"(?:వివరంగా|డీటెయిల్ ?గా|detail ?గా|పొడవుగా|పొడుగ్గా|పొడుగుగా|ఎక్కువగా|ఎక్కువసేపు|ఎక్కువ|చాలా సేపు|లాంగ్ ?గా|లెంగ్తీగా|అంత|ఇంత)"
_TA_SHORT = r"(?:சுருக்கமா|கம்மியா|குறைவா|குறைச்சு|குறைச்சலா|சுருக்கி|ஷார்ட்டா|ஷார்ட் ?ஆ|short ?ஆ|சின்னதா|சின்ன சின்ன)"
_TA_LONG = r"(?:நீளமா|நீட்டி|விரிவா|விவரமா|டீடெயிலா|detail ?ஆ|அதிகமா|அதிகம்|ரொம்ப நேரம்|ரொம்ப|இவ்வளவு)"
_TE_POLITE = r"(?:మర్యాదగా|మర్యాద ఇచ్చి|గౌరవంగా|గౌరవం ఇచ్చి|పద్ధతిగా|వినయంగా|పొలైట్ ?గా|polite ?గా|ఫార్మల్ ?గా|formal ?గా)"
_TE_CASUAL = r"(?:ఫ్రెండ్లీ ?గా|friendly ?గా|స్నేహంగా|స్నేహితుడిలా\S*|సరదాగా|క్యాజువల్ ?గా|casual ?గా|ఫ్రెండ్ ?లా(?:గా)?)"
_TA_POLITE = r"(?:மரியாதையா|மரியாதை குடுத்து|மரியாதை கொடுத்து|பணிவா|பண்பா|கௌரவமா|பொலைட்டா|polite ?ஆ|ஃபார்மலா|பார்மலா|formal ?ஆ)"
_TA_CASUAL = r"(?:ஃப்ரெண்ட்லியா|ப்ரெண்ட்லியா|ஃபிரெண்ட்லியா|friendly ?ஆ|நண்பன் மாதிரி|நண்பர் மாதிரி|ஃப்ரெண்ட் மாதிரி|ப்ரெண்ட் மாதிரி|சகஜமா|கேஷுவலா|casual ?ஆ|ஜாலியா)"
_EN_TALK = r"\b(?:talk|speak|answer|reply|respond|say (?:it|things)|talking|speaking)\b"
_EN_NOT = r"\b(?:don'?t|do not|stop|not|never)\b"
# In order: the first match for each setting wins, so refusals come before the plain requests.
_STYLES = tuple((setting, value, re.compile(pattern, re.I)) for setting, value, pattern in (
    ("reply_length", "normal", rf"{_EN_NOT}[^.?!]{{0,12}}(?:talk|speak|answer|be|talking|speaking)[^.?!]{{0,12}}\b(?:short|brief)"),
    ("reply_length", "normal", r"\b(?:normal|usual|regular) (?:length|answers|replies)\b|\b(?:talk|speak|answer|reply) normally\b"),
    ("reply_length", "short", rf"{_EN_NOT} (?:\w+ )?(?:talk|speak|talking|speaking|say|give)[^.?!]{{0,14}}\b(?:much|long|longer|a lot|lengthy|lectures?|speech(?:es)?)\b"),
    ("reply_length", "short", r"\byou (?:talk|speak|say|are talking|are speaking) (?:way )?(?:too|so) (?:much|long)|\b(?:answers?|repl(?:y|ies)|sentences) (?:is|are) (?:too|so|very) (?:long|big)"),
    ("reply_length", "short", rf"{_EN_TALK}[^.?!]{{0,20}}?\b(?:short|shorter|shortly|brief|briefly|concise|concisely|less|fewer words)\b"),
    ("reply_length", "short", r"\b(?:keep|make|cut) (?:it|this|your \w+|the (?:answers?|repl(?:y|ies)))(?: \w+)? ?(?:short|shorter|brief|briefer|concise)\b|\bbe (?:\w+ )?(?:brief|briefer|concise)\b"),
    ("reply_length", "short", r"\b(?:short|shorter|brief) (?:answers?|replies|reply|sentences)\b|^(?:a bit |a little )?(?:shorter|briefer)[.!]?$|\bless talk(?:ing)?\b|\b(?:use|in) (?:fewer|less) words\b|\bone[- ](?:line|sentence) (?:answers?|replies)\b"),
    ("reply_length", "short", rf"{_EN_TALK}[^.?!]{{0,12}}\bin (?:just )?(?:one|a single|two) (?:lines?|sentences?)\b|(?:ఒక్క|ఒకే|ఒక) (?:లైన్|ముక్క|వాక్యం)\S* (?:చెప్ప|ఆన్సర్)|(?:ஒரே|ஒரு) (?:வரி|லைன்)\S* (?:சொல்|பதில்)"),
    ("reply_length", "detailed", rf"{_EN_TALK}[^.?!]{{0,20}}?\b(?:longer|more detail|more details|more(?= ?(?:$|[.,!?])))\b|\b(?:longer|detailed|more detailed) (?:answers?|replies)\b"),
    ("formality", "casual", rf"{_EN_NOT}[^.?!]{{0,20}}\b(?:formal|formally|polite|politely|stiff)\b|\btoo formal\b"),
    ("formality", "polite", rf"{_EN_NOT}[^.?!]{{0,20}}\b(?:rude|rudely|casual|casually|harsh|harshly)\b|\b(?:too casual|so rude)\b"),
    ("formality", "polite", rf"(?:{_EN_TALK}|\bbe\b|\bsound\b|\btreat me\b)[^.?!]{{0,20}}?\b(?:polite|politely|politer|respect|respectful|respectfully|formal|formally|courteous|courteously|nicely)\b|\bshow (?:me )?(?:some |more )?respect\b"),
    ("formality", "casual", rf"(?:{_EN_TALK}|\bbe\b|\bsound\b)[^.?!]{{0,20}}?\b(?:casual|casually|friendly|friendlier|informal|informally|like a friend|relaxed)\b"),
    ("formality", "normal", r"\b(?:talk|speak) normally\b"),
    ("reply_length", "normal", _TE_SHORT + _TE_TALK + ")" + _TE_NOT),
    ("reply_length", "short", _TE_LONG + _TE_TALK + ")" + _TE_NOT),
    ("reply_length", "short", _TE_SHORT + _TE_TALK + ")"),
    ("reply_length", "detailed", r"(?:వివరంగా|డీటెయిల్ ?గా|detail ?గా|ఇంకొంచెం ఎక్కువ|ఎక్కువగా)[^.?!]{0,12}?మాట్లాడ"),
    ("formality", "casual", _TE_POLITE + _TE_TALK + ")" + _TE_NOT),
    ("formality", "polite", _TE_POLITE + _TE_TALK + "|ఉండ|పిలు|పిలవ)|" + _START + r"(?:నువ్వు|ఏంటి రా|రా) (?:అని )?(?:అనొద్దు|అనకు|అనకండి|పిలవొద్దు|పిలవకు)|నన్ను మీరు (?:అని|అను)|(?<!\S)మీరు అని (?:పిలు|పిలవ|మాట్లాడ|అను)"),
    ("formality", "casual", _TE_CASUAL + _TE_TALK + "|ఉండ)"),
    ("reply_length", "normal", _TA_SHORT + _TA_TALK + ")" + _TA_NOT),
    ("reply_length", "short", _TA_LONG + _TA_TALK + ")(?:" + _TA_NOT + r"|\S* ?(?:வேண்டாம்|வேணாம்))"),
    ("reply_length", "short", _TA_SHORT + _TA_TALK + ")"),
    ("reply_length", "detailed", r"(?:விரிவா|விவரமா|டீடெயிலா|நீளமா|இன்னும் கொஞ்சம் அதிகமா)[^.?!]{0,12}?பேசு"),
    ("formality", "casual", _TA_POLITE + _TA_TALK + ")" + _TA_NOT),
    ("formality", "polite", _TA_POLITE + _TA_TALK + r"|கூப்பிடு|நடந்து)|" + r"(?:நீ வா போ|வா போ|நீ)ன்னு (?:பேசாத|சொல்லாத|கூப்பிடாத)"),
    ("formality", "casual", _TA_CASUAL + _TA_TALK + "|நடந்து)"),
))
# They want a change but did not say to what.
_VAGUE = (
    ("assistant_name", re.compile(r"\b(?:change your name|(?:i )?(?:want|need) (?:to give you )?(?:a |another )?(?:new |different )?name for you|(?:i )?(?:don't|do not) like your name|give you (?:a|another) (?:new )?name)\b|"
                                  r"(?:నీ|మీ) పేరు (?:మార్చ|నచ్చలేదు|బాలేదు|బాగోలేదు)|(?:உன்|உங்க|உங்கள்) (?:பேரை|பெயரை|பேர்|பேரு) (?:மாத்|மாற்ற|பிடிக்கல)", re.I)),
    ("user_name", re.compile(r"\b(?:call me (?:something else|by another name|another name|differently|properly)|(?:that'?s|that is) not my name|you got my name wrong|wrong name|change my name|change (?:how|what) you call me)\b|"
                             r"(?:అది )?నా పేరు (?:అది )?(?:కాదు|తప్పు|మార్చ)|నన్ను వేరేలా పిల|(?:அது )?என் (?:பேரு|பேர்|பெயர்) (?:அது )?(?:இல்ல|இல்லை|தப்பு|மாத்)|என்னை வேற மாதிரி கூப்பிடு", re.I)),
    ("style", re.compile(r"\b(?:change (?:how|the way) you (?:talk|speak)|(?:talk|speak) (?:differently|properly|in another way)|i (?:don't|do not) like (?:how|the way) you (?:talk|speak))\b|"
                         r"(?:నువ్వు |మీరు )?మాట్లాడే (?:విధానం|తీరు|పద్ధతి) (?:మార్చ|నచ్చలేదు|బాలేదు)|వేరేలా మాట్లాడ|(?:நீங்க |நீ )?பேசுற (?:விதம்|விதத்தை|முறை) (?:மாத்|பிடிக்கல)|வேற மாதிரி பேசு", re.I)),
)
_NOT_THAT = re.compile(r"\b(?:don'?t|do not|stop) call(?:ing)? me (?:that|like that|this|anything)\b|అలా (?:పిలవొద్దు|పిలవకు|పిలవకండి|పిలవవద్దు|అనొద్దు|అనకు)|"
                       r"(?:அப்படி|அந்த மாதிரி) (?:கூப்பிடாத\S*|கூப்பிட வேண்டாம்)", re.I)

# What may be left over when the whole message was about preferences.
_FILLER = frozenset("""hey saakh ok okay please yes no so and but just only name my me i i'm it that like thanks thank you will to a bit little more very
can could would from now on today is fine enough good better then right dude feels makes feel don't hate prefer old uncomfortable odd strange
అండి సరే కొంచెం నాకు నచ్చదు నచ్చలేదు ఇక ప్లీజ్ సాఖ్ చాలు మాత్రం నా పేరు అని నన్ను పిలువు పిలవండి మాట్లాడు మాట్లాడండి చెప్పు చెప్పండి కానీ నువ్వు మీరు నీ మీ బాగుంటుంది
మాట్లాడితే சரி கொஞ்சம் எனக்கு பிடிக்கல பிடிக்காது சாக் போதும் மட்டும் என் பேர் பேரு னு கூப்பிடு கூப்பிடுங்க பேசு பேசுங்க சொல்லு சொல்லுங்க ஆனா நீங்க நீ என்னை
வேண்டாம் வேணாம் వద్దు""".split())


@dataclass
class Understood:
    changes: dict = field(default_factory=dict)
    ask: str | None = None  # user_name, assistant_name or style, when a question is needed
    whole: bool = False  # Nothing else was said, so the confirmation is the whole reply.


def _without_quotative(word):
    """ரவின்னு, கண்ணன்னு and அண்ணானு without the "called" ending."""
    for ending, keep in (("ன்னு", ""), ("னு", "")):
        if word.endswith(ending):
            stem = word[:-len(ending)]
            if ending == "ன்னு" and stem and not re.search("[\u0BBE-\u0BCCA-Za-z]$", stem):
                return word[:-len("னு")]  # கண்ணன் + னு
            return stem.rstrip("-")
    return word


def _tokens(text, stop=_CUT):
    """The words of a possible name, up to the first word that cannot belong to one."""
    found = []
    for raw in text.split():
        word = _without_quotative(raw.strip("\"'“”()[]-"))
        if not word:
            continue
        if not found and word.casefold() in _LEAD:
            continue
        ends = word != raw.strip("\"'“”()[]-")
        if re.fullmatch("[\u0C00-\u0C7F]+గా", word) and len(word) > 4:  # సఖిగా మార్చుకో
            word, ends = word[:-2], True
        if word.casefold() in stop or _CUT_START.match(word) or not names.valid(word) and len(word) != 1:
            break
        found.append(word)
        if ends:
            break
    return found


def _person(text):
    """(name, form of address) from words such as "Ravi anna"; either may be None."""
    found = _tokens(text)
    if not found:
        return None, None
    address = names.address_key(found[-1])
    for index, word in enumerate(found):  # "Ravi anna నా షాపు ..." ends at the form of address.
        if index and names.address_key(word):
            found, address = found[:index + 1], names.address_key(word)
            break
    if address:
        found = found[:-1]
    elif len(found) > 2:
        found = found[:1]  # It ran on into the next sentence.
    name = " ".join(word if names.INDIAN.search(word) or word[:1].isupper() else word.capitalize() for word in found)
    return (name if names.valid(name) and name.casefold() not in _NOT_NAMES else None), address


def _address(key):
    return {"address": key, "address_custom": None} if key in memory.ADDRESSES else {"address": "custom", "address_custom": key}


def _search(patterns, text):
    """The first match and the text without it."""
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            return match, (text[:match.start()] + " " + _after(match, text)).strip()
    return None, text


def _after(match, text):
    """The text behind a match, from the next whole word."""
    return re.sub(r"^[^\s,.!?;:]+", "", text[match.end():])


def _cut_name(match, text, used):
    """Put back what followed the name, so that the rest of the message is still answered."""
    group = next(index for index, value in enumerate(match.groups(), 1) if value)
    after = match.group(group).split()
    return (text[:match.start()] + " " + " ".join(after[used:]) + " " + _after(match, text)).strip()


def _used(captured):
    """How many of the captured words belong to the name."""
    lead = sum(1 for word in captured.split()[:1] if word.casefold() in _LEAD)
    name, address = _person(captured)
    return lead + len((name or "").split()) + bool(address)


def _styles(text):
    """The length and tone that a message asks for, and the text without those requests.

    A clause about customers or money is no request, and neither is what follows it in the same sentence:
    "Should I talk to customers and be polite?"
    """
    changes, left = {}, []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        others = False
        for clause in re.split(r"(?<=[,;])\s+|\s+(?=and\b|but\b)", sentence):
            others = others or bool(_OTHERS.search(clause))
            for setting, value, pattern in () if others else _STYLES:
                found = pattern.search(clause)
                if found:
                    changes.setdefault(setting, value)
                    clause = clause[:found.start()] + " " + _after(found, clause)
            left.append(clause)
    return changes, " ".join(" ".join(left).split())


def understand(text, current, *, expecting=None):
    """What a message asks to change, or None. `expecting` is the question that Saakh has just asked."""
    original = names.plain(text)
    rest = " ".join(_POLITE_WORDS.sub(" ", _LASTING.sub(" ", original)).split())
    changes, ask = {}, None
    refused = False

    if _NOT_THAT.search(rest):
        rest, refused = _NOT_THAT.sub(" ", rest).strip(), True
        if current.get("address") not in (None, "none"):
            changes.update(_address("none"))
        else:
            ask = "user_name"
    match, without = _search(_REFUSES, rest)
    if match:
        name, address = _person(match.group(1))
        if address:
            changes.update(_address("none"))
            rest, refused = _cut_name(match, rest, _used(match.group(1))) if match.re is _REFUSES[0] else without, True
        elif name and re.search(r"\b(?:call|address)", match.group(), re.I):
            if (current.get("user_name") or "").casefold() == name.casefold():
                changes["user_name"] = None
            rest, refused, ask = without, True, "user_name"
    match, _ = _search(_RENAMES, rest)
    if not match and _LASTING.search(original):
        match = re.match(r"^(?:and |so )?you(?:'re| are| will be) " + _X, rest, re.I)
    if match:
        found = _tokens(match.group(1))[:2]
        name = " ".join(word if names.INDIAN.search(word) or word[:1].isupper() else word.capitalize() for word in found)
        if names.valid(name) and name.casefold() not in _NOT_NAMES:
            changes["assistant_name"] = None if names.is_saakh(name) else name
            rest = _cut_name(match, rest, len(found))
    if _BY_NAME.search(rest):
        rest = (rest[:_BY_NAME.search(rest).start()] + " " + _after(_BY_NAME.search(rest), rest)).strip()
        changes.update(_address("none"))
    for patterns, only_name in ((_CALLS_ME, True), (_MY_NAME, False)):
        found, _ = _search(patterns, rest)
        name, address = _person(found.group(1)) if found else (None, None)
        if not name and address and _SOMEONE_ELSE.search(rest[:found.start()]):
            continue  # "Kumar will call me sir"
        if name or address:
            rest = _cut_name(found, rest, _used(found.group(1)))
            if name:
                changes["user_name"] = name
            if address:
                changes.update(_address(address))
            elif only_name:
                changes.update(_address("none"))
            ask = None
            break
    if refused and "user_name" not in changes:
        found = _JUST.search(rest)
        name, address = _person(found.group(1) or found.group(2)) if found else (None, None)
        if name:
            changes["user_name"], ask = name, None
            if address:
                changes.update(_address(address))
            rest = rest.replace(found.group(), " ").strip()
    styles, rest = _styles(rest)
    changes.update(styles)
    if not changes and not ask:
        ask = next((topic for topic, pattern in _VAGUE if pattern.search(rest)), None)
        if ask:
            return Understood(ask=ask, whole=True)
        return _expected(original, expecting)
    left = [word for word in re.findall(r"[^\s,.!?;:\"]+", rest.casefold()) if word not in _FILLER]
    whole = not left or len(left) == 1 and not re.search(r"\d|\?", rest)
    return Understood(changes, ask if not changes.get("user_name") else None, whole)


def _expected(text, expecting):
    """A bare answer such as "Ravi" or "I'm Ravi" counts only right after the question about the name."""
    if expecting not in ("user_name", "assistant_name") or "?" in text or re.search(r"\d", text):
        return None
    lead = _I_AM.match(text)
    words = (lead.group(1) if lead else text).strip(" .,!").split()
    words = [word for word in words if word.casefold().strip(",.") not in ("here", "andi", "అండి", "ங்க", "speaking")]
    if words and re.fullmatch("[\u0C00-\u0C7F]{3,}ని", words[-1]) and lead:
        words[-1] = words[-1][:-2]  # నేను రవిని
    name, address = _person(" ".join(words))
    size = len((name or "").split()) + bool(address)
    capitals = all(word[:1].isupper() for word in words)
    if not name or size != len(words) or size > 1 and not (address or capitals) or live.is_plain_greeting(text):
        return None
    if expecting == "assistant_name":
        return Understood({"assistant_name": None if names.is_saakh(name) else name}, whole=True)
    return Understood({"user_name": name, **(_address(address) if address else {})}, whole=True)


# The tool for everything that the patterns above do not know.
SCHEMA = {
    "user_name": {"type": "string", "description": "The owner's own name exactly as they said it, without sir, anna or garu"},
    "address": {"type": "string", "enum": list(memory.ADDRESSES), "description":
                "The word to add to their name. none: no such word, such as after \"don't call me sir\""},
    "address_custom": {"type": "string", "description": "Only with address custom: the word they asked for, such as boss or madam"},
    "assistant_name": {"type": "string", "description": "The new name they gave you"},
    "reply_length": {"type": "string", "enum": list(memory.REPLY_LENGTHS)},
    "formality": {"type": "string", "enum": list(memory.FORMALITIES)},
}


def _was_said(name, text):
    """True when the owner said the name, in any script: రవి and Ravi are the same."""
    said = re.findall(r"[\u0B80-\u0BFF\u0C00-\u0C7F]+|[^\W\d_]+", names.plain(text).casefold())
    return all(any(heard == word or len(word) > 2 and heard.startswith(word) or
                   bool(names.INDIAN.search(heard)) != bool(names.INDIAN.search(word)) and
                   verifier._sounds(names.to_latin(heard)) == verifier._sounds(names.to_latin(word))
                   for heard in said) for word in name.casefold().split())


def checked(args, user_text):
    """The changes that the tool may save. Raises ValueError for anything outside the strict schema."""
    if not isinstance(args, dict) or not args or set(args) - set(SCHEMA):
        raise ValueError("unknown_field")
    changes = {}
    for key, value in args.items():
        if not isinstance(value, str) or "enum" in SCHEMA[key] and value not in SCHEMA[key]["enum"]:
            raise ValueError(key)
        value = names.plain(value)
        if key in ("user_name", "assistant_name", "address_custom"):
            if not names.valid(value) or not _was_said(value, user_text):
                raise ValueError(key)
            if key == "address_custom":
                value = names.address_key(value) or value
        changes[key] = value
    if names.is_saakh(changes.get("assistant_name") or ""):
        changes["assistant_name"] = None
    if changes.get("address_custom") in memory.ADDRESSES:
        changes["address"] = changes["address_custom"]
    if changes.get("address") == "custom" and not changes.get("address_custom"):
        raise ValueError("address_custom")
    if "address" in changes:
        changes["address_custom"] = changes.get("address_custom") if changes["address"] == "custom" else None
    elif "address_custom" in changes:
        changes["address"] = "custom"
    return changes


# What Saakh says about it
ASK = {
    "user_name": {"en-IN": "What should I call you?", "te-IN": "మిమ్మల్ని ఏమని పిలవాలి?", "ta-IN": "உங்களை எப்படி கூப்பிடணும்?"},
    "assistant_name": {"en-IN": "What name would you like for me?", "te-IN": "నాకు ఏ పేరు పెడతారు?", "ta-IN": "எனக்கு என்ன பேர் வைக்கிறீங்க?"},
    "style": {"en-IN": "Should I talk shorter, or more politely?", "te-IN": "ఇంకా తక్కువగా మాట్లాడాలా, ఇంకా మర్యాదగా మాట్లాడాలా?",
              "ta-IN": "இன்னும் சுருக்கமா பேசணுமா, இன்னும் மரியாதையா பேசணுமா?"},
}
_LINES = {
    "en-IN": {"called": "Okay, {owner}.", "met": "Nice to meet you, {owner}. Tell me about your business.", "plain": "Okay, I won't call you that again.",
              "assistant": "Okay, I'm {assistant} from now on, still your AI.",
              "short": "Okay, I'll keep it short.", "detailed": "Okay, I'll explain a little more.", "normal_length": "Okay, back to the usual length.",
              "polite": "Certainly, I will speak more politely.", "casual": "Sure, we'll keep it relaxed.", "normal_tone": "Okay, I'll talk the usual way."},
    "te-IN": {"called": "సరే, {owner}.", "met": "సంతోషం, {owner}. మీ వ్యాపారం గురించి చెప్పండి.", "plain": "సరే, ఇక అలా పిలవను.",
              "assistant": "సరే, ఇక నుంచి నా పేరు {assistant}, కానీ నేను AI నే.",
              "short": "సరే, తక్కువగా చెప్తాను.", "detailed": "సరే, ఇంకొంచెం వివరంగా చెప్తాను.", "normal_length": "సరే, మామూలుగా చెప్తాను.",
              "polite": "తప్పకుండా అండి, ఇక మర్యాదగా మాట్లాడతాను.", "casual": "సరే, ఫ్రెండ్లీగా మాట్లాడుకుందాం.", "normal_tone": "సరే, మామూలుగా మాట్లాడతాను."},
    "ta-IN": {"called": "சரி, {owner}.", "met": "சந்தோஷம், {owner}. உங்க வியாபாரத்தைப் பத்தி சொல்லுங்க.", "plain": "சரி, இனிமே அப்படி கூப்பிட மாட்டேன்.",
              "assistant": "சரி, இனிமே என் பேர் {assistant}, ஆனா நான் AI தான்.",
              "short": "சரி, சுருக்கமா சொல்றேன்.", "detailed": "சரி, இன்னும் கொஞ்சம் விவரமா சொல்றேன்.", "normal_length": "சரி, வழக்கம் போல சொல்றேன்.",
              "polite": "கண்டிப்பா, இனிமே மரியாதையா பேசுறேன்.", "casual": "சரி, நண்பர் மாதிரி பேசலாம்.", "normal_tone": "சரி, வழக்கம் போல பேசுறேன்."},
}


def confirmation(changes, prefs, language, *, met=False):
    """One or two short sentences that already use the new settings."""
    lines, said = _LINES[language], []
    owner = names.call_name(prefs, language)
    if "user_name" in changes or "address" in changes:
        if changes.get("user_name") and met:
            said.append(lines["met"].format(owner=owner))
        elif owner and (changes.get("user_name") or changes.get("address") != "none"):
            said.append(lines["called"].format(owner=owner))
        else:
            said.append(lines["plain"])
    if "assistant_name" in changes:
        said.append(lines["assistant"].format(assistant=names.assistant(prefs, language)))
    for key, normal in (("reply_length", "normal_length"), ("formality", "normal_tone")):
        if key in changes:
            said.append(lines[normal if changes[key] == "normal" else changes[key]])
    return " ".join(said[:2])


_ASKS_IF_AI = re.compile(
    r"\bare you (?:really |actually |just |even )*(?:an? |the )?(?:real |actual |live )?(?:ai\b|a\.i|human|person|robot|bot\b|machine|computer|man\b|woman\b|girl\b|recording)|"
    r"\bare you real\b(?! estate)|\b(?:am i|are we) (?:talking|speaking) (?:to|with) (?:an? )?(?:real |actual )?(?:ai\b|human|person|robot|bot\b|machine|computer)|"
    r"\bis (?:this|that) (?:an? )?(?:real |actual )?(?:ai\b|human|person|robot|bot\b|machine|computer|recording)|\bwho are you\b|\bwhat are you\b(?= *(?:$|[?.!,]))|"
    r"(?:నువ్వు|మీరు|నీవు)(?: నిజంగా| అసలు)? ?(?:మనిషి|మనిషే|మనిషా|మనిషివా|రోబో|మెషిన్|కంప్యూటర్|ఏఐ|AI\b|ఎవరు)|మనిషే(?:నా|నా\?)|మనిషితో(?:నేనా|నా)|"
    r"(?:நீங்கள்|நீங்க|நீ)(?: உண்மையில| உண்மையா| நிஜமா)?\S* ?(?:மனுஷ|மனித|ரோபோ|மெஷின்|கம்ப்யூட்ட|ஏஐ|AI|யார)|மனுஷ(?:ங்க|ன்)கிட்ட(?:யா|வா) பேசு", re.I)
I_AM_AI = {
    "en-IN": "I'm an AI, not a person. I'm {assistant}, your AI business partner.",
    "te-IN": "నేను మనిషిని కాదు, AI ని. నేను {assistant}, కృత్రిమ మేధస్సు వ్యాపార భాగస్వామిని.",
    "ta-IN": "நான் மனிதர் இல்ல, AI தான். நான் {assistant}, செயற்கை நுண்ணறிவு வணிகத் துணை.",
}


def asks_if_ai(text):
    return bool(_ASKS_IF_AI.search(names.plain(text)))


def i_am_ai(prefs, language):
    return I_AM_AI[language].format(assistant=names.assistant(prefs, language))


SENTENCES = {"short": 2, "normal": 3, "detailed": 4}


def prompt(prefs, language, *, name_known=False):
    """The lines for the model. Names were checked to be letters only."""
    owner, own = names.call_name(prefs, language), names.assistant(prefs, language)
    lines = [f"Your name in this call is {own}. You are an AI whatever your name is, and you say so when asked."
             if prefs.get("assistant_name") else ""]
    if owner:
        lines.append(f'Call the owner "{owner}", at most once in a reply, and often not at all.')
    elif prefs.get("address") == "none":
        lines.append("Use no word such as sir, madam, anna, akka or garu for the owner.")
    if not prefs.get("user_name") and not name_known:
        lines.append("You do not know the owner's name. Never invent one.")
    lines.append({"short": "The owner wants short answers: one short sentence if that is enough, never more than 2, even in advice.",
                  "detailed": "The owner wants a little more explanation: 3 or 4 short sentences.",
                  "normal": "Stop after 3 short sentences."}[prefs["reply_length"]])
    lines.append({"polite": "The owner wants extra politeness: respectful, a little formal, no slang.",
                  "casual": "The owner wants a relaxed tone, like a friend.", "normal": ""}[prefs["formality"]])
    return " ".join(filter(None, lines))
