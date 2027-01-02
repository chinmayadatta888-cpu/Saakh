"""Language registry and approved backend wording for Saakh."""

from dataclasses import dataclass


class UnsupportedLanguage(ValueError):
    """The requested Saakh language is not supported."""


@dataclass(frozen=True)
class Language:
    code: str
    display_name: str
    default_stt_mode: str
    tts_speaker: str


LANGUAGES = {
    "ta-IN": Language(
        code="ta-IN", display_name="தமிழ்", default_stt_mode="codemix",
        tts_speaker="ishita",
    ),
    "te-IN": Language(
        code="te-IN", display_name="తెలుగు", default_stt_mode="codemix",
        tts_speaker="neha",
    ),
    "en-IN": Language(
        code="en-IN", display_name="English", default_stt_mode="transcribe",
        tts_speaker="ratan",
    ),
}


STRINGS = {
    "ta-IN": {
        "consent": "நான் சாக், ஒரு செயற்கை நுண்ணறிவு (AI). பதிலளிக்க, உங்கள் குரல், பேச்சு, உங்களையும் வணிகத்தையும் பற்றி எனக்கு நினைவிருப்பவை ஆகியவற்றை வெளி ஆன்லைன் சேவைகளுக்கு அனுப்புவேன். அவர்கள் அவற்றை வைத்திருக்கலாம், தங்கள் சேவையை மேம்படுத்தவும் பயன்படுத்தலாம். அடுத்த முறை உதவ, நானும் சேமிப்பேன். என்னிடம் உள்ளதை எப்போதும் நீக்கலாம்; ஆனால் அவர்களிடம் உள்ளது நீங்காது. இது டெமோ: கற்பனை விவரங்களை மட்டும் சொல்லுங்கள்.",
        "consent_declined": "சுயவிவரம் உருவாக்கப்படவில்லை. பதிவுகளைச் சேமிக்க ஒப்புதல் அளிக்கவும்.",
        "consent_required": "தொடங்குவதற்கு முன் ஒப்புதல் அளிக்கவும்.",
        "pin_locked": "ஐந்து தவறான முயற்சிகளுக்குப் பிறகு PIN 15 நிமிடங்கள் பூட்டப்பட்டுள்ளது. பிறகு மீண்டும் முயற்சிக்கவும்.",
        "invalid_pin": "PIN தவறாக உள்ளது.",
        "pin_not_set": "இந்தச் செயலைப் பயன்படுத்துவதற்கு முன் PIN அமைக்கவும்.",
        "identity_error": "சுயவிவரக் கோரிக்கையைப் பயன்படுத்த முடியவில்லை. விவரங்களைச் சரிபார்த்து மீண்டும் முயற்சிக்கவும்.",
        "identity_config": "சுயவிவரப் பாதுகாப்பு அமைப்பு இல்லை அல்லது போதுமான நீளமில்லை. உள்ளூர் PHONE_HASH_KEY அமைப்பைச் சரிபார்த்து சேவையகத்தை மீண்டும் தொடங்கவும்.",
        "stt_400": "ஒலிப்பதிவைப் படிக்க முடியவில்லை. அதன் வடிவத்தைச் சரிபார்த்து மீண்டும் முயற்சிக்கவும்.",
        "stt_402": "பேச்சுச் சேவைக்கான கிரெடிட் இல்லை. சேவை இருப்பைச் சரிபார்க்கவும்.",
        "stt_403": "பேச்சுச் சேவைக்கான அணுகல் மறுக்கப்பட்டது. சேவை அனுமதியைச் சரிபார்க்கவும்.",
        "stt_error": "ஒலிப்பதிவை எழுத்தாக்க முடியவில்லை. மீண்டும் முயற்சிக்கவும்.",
        "extraction_error": "வணிக விவரங்களைப் புரிந்துகொள்ள முடியவில்லை. ஒரு விற்பனை அல்லது செலவைச் சொல்லி மீண்டும் முயற்சிக்கவும்.",
        "validation_error": "சில விவரங்கள் விடுபட்டுள்ளன அல்லது தவறாக உள்ளன. சரிபார்த்து மீண்டும் முயற்சிக்கவும்.",
        "generic_error": "ஏதோ தவறு ஏற்பட்டது. மீண்டும் முயற்சிக்கவும்.",
        "unsupported_language": "இந்த மொழி ஆதரிக்கப்படவில்லை. கிடைக்கும் மொழிகளில் ஒன்றைத் தேர்ந்தெடுக்கவும்.",
        "pin_saved": "PIN சேமிக்கப்பட்டது.",
        "data_deleted": "எல்லாம் நீக்கப்பட்டது. புதிதாகத் தொடங்கலாம்.",
        "undo_done": "சரி, கடைசியாக உறுதிசெய்த பதிவு நீக்கப்பட்டது. மீதமுள்ள பதிவுகள் சரிபார்க்கப்பட்டன.",
        "undo_nothing": "திரும்பப்பெற புதிய உறுதிசெய்த பதிவு இல்லை.",
        "card_shared": "உங்கள் சாக் கார்டு இப்போது பகிரப்படுகிறது.",
        "card_unshared": "உங்கள் சாக் கார்டு இனி பகிரப்படாது.",
        "page_not_found": "இந்தப் பக்கம் அல்லது பதிவு கிடைக்கவில்லை.",
        "audio_too_large": "ஒலிக்கோப்பு மிகப் பெரியது. சிறிய கோப்பைத் தேர்ந்தெடுக்கவும்.",
        "request_error": "கோரிக்கையை நிறைவேற்ற முடியவில்லை. மீண்டும் முயற்சிக்கவும்.",
        "insight.input_cost_rise": "வாங்கிய பொருளின் அலகு விலை ₹{old} இலிருந்து ₹{new} ஆக உயர்ந்துள்ளது ({rise}%). இப்போதைய பதிவிட்ட விற்பனை அளவில், ஒவ்வொரு விற்பனை அலகுக்கும் சுமார் ₹{extra} கூடுதல் செலவாகலாம். விற்பனை விலையைப் பரிசீலிக்கலாம்.",
        "insight.input_cost_rise_small": "வாங்கிய பொருளின் அலகு விலை ₹{old} இலிருந்து ₹{new} ஆக உயர்ந்துள்ளது ({rise}%). பதிவிட்ட அளவுகளின் மொத்தக் கூடுதல் செலவு சுமார் ₹{total}. விற்பனை விலையைப் பரிசீலிக்கலாம்.",
        "insight.dues_high": "வாடிக்கையாளர்களிடமிருந்து ₹{dues} வரவேண்டியுள்ளது. இது பதிவிட்ட விற்பனைத் தொகையில் {share}%. நிலுவை குறித்து அவர்களிடம் கேட்கலாம்.",
        "insight.margin_drop": "செலவைக் கழித்த பின் மீதமுள்ள தொகை {previous} இலிருந்து {current} ஆகக் குறைந்துள்ளது. விற்பனையிலும் செலவிலும் என்ன மாறியது என்று பார்க்கலாம்.",
        "insight.none": "பதிவுகளில் பெரிய மாற்றம் தெரியவில்லை. இன்று விற்பனையில் என்ன நன்றாக நடந்தது?",
        "insufficient.too_few_days": "இரு காலங்களையும் ஒப்பிடப் போதுமான வணிக நாள் பதிவுகள் இல்லை. மேலும் நாட்களில் விற்பனையையும் செலவுகளையும் பதிவு செய்யுங்கள்.",
        "insufficient.different_record_types": "இரு காலங்களிலும் ஒப்பிடக்கூடிய விற்பனை மற்றும் செலவு பதிவுகள் தேவை. விடுபட்ட வகையை மேலும் நாட்களில் பதிவு செய்யுங்கள்.",
        "insufficient.unit_mismatch": "இரு காலங்களிலும் ஒரே பொருளை ஒரே அலகில் வாங்கிய பதிவுகள் தேவை. ஒரே அலகைத் தொடர்ந்து பதிவு செய்யுங்கள்.",
    },
    "te-IN": {
        "consent": "నేను సాఖ్, ఒక కృత్రిమ మేధస్సు (AI). మీకు జవాబు ఇవ్వడానికి మీ గొంతు, మీ మాటలు, మీ గురించీ మీ వ్యాపారం గురించీ నాకు గుర్తున్న విషయాలను బయటి ఆన్‌లైన్ సేవలకు పంపుతాను. వారు వాటిని ఉంచుకోవచ్చు, తమ సేవలను మెరుగుపరచడానికి వాడుకోవచ్చు. తర్వాతిసారి సహాయం చేయడానికి, మీరు చెప్పేది నేను కూడా భద్రపరుస్తాను. నా దగ్గర ఉన్నదాన్ని మీరు ఎప్పుడైనా తొలగించవచ్చు, కానీ దాంతో వారి దగ్గర ఉన్నది తొలగిపోదు. ఇది డెమో మాత్రమే, కాబట్టి కల్పిత వివరాలే చెప్పండి.",
        "consent_declined": "ప్రొఫైల్ సృష్టించలేదు. రికార్డులను భద్రపరచడానికి అంగీకారం ఇవ్వండి.",
        "consent_required": "ప్రారంభించే ముందు అంగీకారం ఇవ్వండి.",
        "pin_locked": "ఐదు తప్పు ప్రయత్నాల తర్వాత PIN 15 నిమిషాలు లాక్ అయింది. తర్వాత మళ్లీ ప్రయత్నించండి.",
        "invalid_pin": "PIN తప్పుగా ఉంది.",
        "pin_not_set": "ఈ చర్యకు ముందు PIN సెట్ చేయండి.",
        "identity_error": "ప్రొఫైల్ అభ్యర్థనను పూర్తి చేయలేకపోయాం. వివరాలు చూసి మళ్లీ ప్రయత్నించండి.",
        "identity_config": "ప్రొఫైల్ భద్రతా సెట్టింగ్ లేదు లేదా సరిపడా పొడవుగా లేదు. స్థానిక PHONE_HASH_KEY సెట్టింగ్‌ను చూసి సర్వర్‌ను మళ్లీ ప్రారంభించండి.",
        "stt_400": "ఈ ఆడియోను చదవలేకపోయాం. ఫార్మాట్ చూసి మళ్లీ ప్రయత్నించండి.",
        "stt_402": "మాట్లాడే సేవకు క్రెడిట్లు అందుబాటులో లేవు. సేవా నిల్వను చూడండి.",
        "stt_403": "మాట్లాడే సేవ ఈ అభ్యర్థనను అనుమతించలేదు. సేవా అనుమతిని చూడండి.",
        "stt_error": "ఈ ఆడియోను వచనంగా మార్చలేకపోయాం. మళ్లీ ప్రయత్నించండి.",
        "extraction_error": "వ్యాపార వివరాలను అర్థం చేసుకోలేకపోయాం. ఒక అమ్మకం లేదా ఖర్చు చెప్పి మళ్లీ ప్రయత్నించండి.",
        "validation_error": "కొన్ని వివరాలు లేవు లేదా సరైనవి కావు. చూసి మళ్లీ ప్రయత్నించండి.",
        "generic_error": "ఏదో తప్పు జరిగింది. మళ్లీ ప్రయత్నించండి.",
        "unsupported_language": "ఈ భాష అందుబాటులో లేదు. అందుబాటులో ఉన్న భాషల్లో ఒకదాన్ని ఎంచుకోండి.",
        "pin_saved": "PIN భద్రపరచబడింది.",
        "data_deleted": "అన్నీ తొలగించాను. కొత్తగా మొదలుపెట్టవచ్చు.",
        "undo_done": "సరే, చివరిగా నిర్ధారించిన నమోదు తొలగించబడింది. మిగిలిన నమోదులు తనిఖీ చేయబడ్డాయి.",
        "undo_nothing": "వెనక్కి తీసుకోవడానికి కొత్తగా నిర్ధారించిన నమోదు లేదు.",
        "card_shared": "మీ సాఖ్ కార్డ్ ఇప్పుడు షేర్ చేయబడింది.",
        "card_unshared": "మీ సాఖ్ కార్డ్ ఇకపై షేర్ చేయబడదు.",
        "page_not_found": "ఈ పేజీ లేదా రికార్డు కనిపించలేదు.",
        "audio_too_large": "ఆడియో ఫైల్ చాలా పెద్దది. చిన్న ఫైల్ ఎంచుకోండి.",
        "request_error": "అభ్యర్థనను పూర్తి చేయలేకపోయాం. మళ్లీ ప్రయత్నించండి.",
        "insight.input_cost_rise": "కొన్న వస్తువు యూనిట్ ధర ₹{old} నుంచి ₹{new}కి పెరిగింది ({rise}%). ఇప్పటి నమోదైన అమ్మకాల ప్రకారం, అమ్మిన ఒక్కో యూనిట్‌కు సుమారు ₹{extra} అదనపు ఖర్చు కావచ్చు. అమ్మకపు ధరను పరిశీలించండి.",
        "insight.input_cost_rise_small": "కొన్న వస్తువు యూనిట్ ధర ₹{old} నుంచి ₹{new}కి పెరిగింది ({rise}%). నమోదు చేసిన పరిమాణాలపై మొత్తం అదనపు ఖర్చు సుమారు ₹{total}. అమ్మకపు ధరను పరిశీలించండి.",
        "insight.dues_high": "వినియోగదారుల నుంచి ₹{dues} రావాల్సి ఉంది. ఇది నమోదైన అమ్మకాలలో {share}%. బాకీ గురించి వారిని అడగవచ్చు.",
        "insight.margin_drop": "ఖర్చులు తీసిన తర్వాత మిగిలిన మొత్తం {previous} నుంచి {current}కి తగ్గింది. అమ్మకాలు లేదా ఖర్చుల్లో ఏమి మారిందో చూడండి.",
        "insight.none": "నమోదుల్లో పెద్ద మార్పు కనిపించలేదు. ఈరోజు అమ్మకాల్లో ఏది బాగా జరిగింది?",
        "insufficient.too_few_days": "ఈ రెండు కాలాలను పోల్చడానికి తగినన్ని వ్యాపార రోజుల నమోదులు లేవు. మరిన్ని రోజులు అమ్మకాలు, ఖర్చులు నమోదు చేయండి.",
        "insufficient.different_record_types": "రెండు కాలాల్లో పోల్చగల అమ్మకాలు, అవసరమైన ఖర్చుల నమోదులు కావాలి. లేని వివరాలను మరిన్ని రోజులు నమోదు చేయండి.",
        "insufficient.unit_mismatch": "రెండు కాలాల్లో ఒకే వస్తువును ఒకే కొలతలో కొన్న నమోదులు కావాలి. ఒకే కొలతను నమోదు చేయండి.",
    },
    "en-IN": {
        "consent": "I'm Saakh, an AI. To answer you, I send your voice, your words and what I remember about you and your business to outside online services. They may keep these and use them to improve their services. I also save what you tell me, so I can help you next time. You can delete my copy at any time, but that does not delete theirs. This is a demo, so please use made-up details only.",
        "consent_declined": "No profile was created. Agree before Saakh saves records.",
        "consent_required": "Please agree before starting.",
        "pin_locked": "The PIN is locked for 15 minutes after five wrong tries. Please try again later.",
        "invalid_pin": "The PIN is incorrect.",
        "pin_not_set": "Set a PIN before using this action.",
        "identity_error": "We could not use this profile request. Check the details and try again.",
        "identity_config": "The profile security setting is missing or too short. Check the local PHONE_HASH_KEY setting and restart the server.",
        "stt_400": "The audio could not be read. Check its format and try again.",
        "stt_402": "Speech service credits are unavailable. Check the service balance.",
        "stt_403": "Speech service access was refused. Check the service permission.",
        "stt_error": "We could not transcribe that audio. Please try again.",
        "extraction_error": "We could not understand the business details. Say one sale or expense and try again.",
        "validation_error": "Some details are missing or invalid. Check them and try again.",
        "generic_error": "Something went wrong. Please try again.",
        "unsupported_language": "This language is not supported. Choose Tamil, Telugu, or English.",
        "pin_saved": "PIN saved.",
        "data_deleted": "Everything is deleted. You can start fresh.",
        "undo_done": "The last confirmed turn was removed. The remaining records were verified.",
        "undo_nothing": "There is no new confirmed turn to undo.",
        "card_shared": "Your Saakh Card is now shared.",
        "card_unshared": "Your Saakh Card is no longer shared.",
        "page_not_found": "This page or record was not found.",
        "audio_too_large": "The audio file is too large. Please choose a smaller file.",
        "request_error": "The request could not be completed. Please try again.",
        "insight.input_cost_rise": "The purchase unit cost rose from ₹{old} to ₹{new} ({rise}%). At the recorded sales volume, that may add about ₹{extra} per unit sold. Consider reviewing its selling price.",
        "insight.input_cost_rise_small": "The purchase unit cost rose from ₹{old} to ₹{new} ({rise}%). The extra cost for the recorded quantities is about ₹{total}. Consider reviewing the selling price.",
        "insight.dues_high": "Customers owe ₹{dues}. That is {share}% of recorded sales. You could ask about the unpaid amount.",
        "insight.margin_drop": "The amount left after expenses fell from {previous} to {current}. Review what changed in sales or expenses.",
        "insight.none": "The records show no major change. What went well in sales today?",
        "insufficient.too_few_days": "There are not enough recorded business days in both periods to compare. Record sales and expenses on more days.",
        "insufficient.different_record_types": "Both periods need comparable sales and required expense records. Record the missing type on more days.",
        "insufficient.unit_mismatch": "Both periods need purchases of the same item using the same unit. Keep recording that item in one unit.",
    },
}


def get_language(code="ta-IN"):
    try:
        return LANGUAGES[code]
    except (KeyError, TypeError):
        raise UnsupportedLanguage("Choose ta-IN, te-IN, or en-IN.") from None


def get_string(language, key, **values):
    """Return a localized UI, error, consent, or approved insight template."""
    get_language(language)
    try:
        template = STRINGS[language][key]
    except KeyError:
        raise KeyError(f"No approved string {key!r} for {language!r}.") from None
    return template.format(**values) if values else template
