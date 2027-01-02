"""Short, deterministic mentor conversations; models can only fill or classify JSON."""

import hashlib
import json
import logging
import queue
import re
import threading
import time
from datetime import date, timedelta
from math import isfinite

from app import (compute, erase, extract, failures, greetings, household, insight, live, memory, names, planner, preferences, rewriter, store,
                 stt, tts, usage as usage_meter)
from app.i18n import get_language

LOG = logging.getLogger(__name__)
INTENTS = {"why", "what_if_price", "what_to_do", "done", "talk_to_person", "other"}
FOLLOW_UP_LIMIT = 3
CLARIFY_LIMIT = 2

# These are approved whole replies. Each act has three choices in each language.
TEMPLATES = {
    "ta-IN": {
        "greeting": [
            "வணக்கம், நான் சாக், செயற்கை நுண்ணறிவு வணிகத் துணை. இன்று விற்பனை எப்படி இருந்தது?",
            "வணக்கம், நான் சாக், செயற்கை நுண்ணறிவு வணிகத் துணை. இன்று வணிகத்தில் என்ன நடந்தது?",
            "நான் சாக், செயற்கை நுண்ணறிவு வணிகத் துணை. இன்று விற்பனை அல்லது மனதில் உள்ள முடிவைப் பகிருங்கள்.",
        ],
        "thread_dues": [
            "நான் சாக், ஒரு செயற்கை நுண்ணறிவு உதவியாளர். முன்பு வாடிக்கையாளரிடம் வரவேண்டிய தொகையைப் பதிவு செய்தோம். அது கிடைத்ததா?",
            "நான் சாக், செயற்கை நுண்ணறிவு. முன்பு ஒரு வணிகத் தொகை வரவேண்டியதாக இருந்தது. அது வந்துவிட்டதா?",
            "நான் சாக் என்ற செயற்கை நுண்ணறிவு உதவியாளர். பழைய வணிகப் பாக்கி செலுத்தப்பட்டதா?",
        ],
        "thread_action": [
            "நான் சாக், ஒரு செயற்கை நுண்ணறிவு உதவியாளர். முன்பு ஒரு வணிகச் செயலைத் தேர்ந்தெடுத்தோம். அதைச் செய்ய முடிந்ததா?",
            "நான் சாக், செயற்கை நுண்ணறிவு. முன்பு பேசின வணிகச் செயலை முயற்சி செய்தீர்களா?",
            "நான் சாக் என்ற செயற்கை நுண்ணறிவு உதவியாளர். முன்பு திட்டமிட்ட வணிகச் செயல் நடந்ததா?",
        ],
        "thread_followup": ["இன்று உங்கள் வணிகம் எப்படி இருந்தது?", "இன்றைய விற்பனை அல்லது செலவு எப்படி இருந்தது?", "இன்று வணிகத்தில் என்ன நடந்தது?"],
        "how_today": ["சரி. இன்று வணிகத்தில் என்ன நடந்தது?", "இன்றைய விற்பனை அல்லது செலவைச் சொல்லுங்கள்.", "இன்று வணிகம் எப்படி நடந்தது?"],
        "empty": ["விற்பனை அல்லது செலவைச் சொல்லுங்கள். பிறகு மீண்டும் கேட்கிறேன்.", "ஒரு விற்பனை அல்லது செலவைச் சொல்லிப் பாருங்கள்.", "வணிகத்தில் நடந்த ஒரு விஷயத்தைச் சொல்லுங்கள்."],
        "clarify_price": ["விற்ற ஒவ்வொன்றின் விலை என்ன?", "ஒரு பொருளின் விற்பனை விலையைச் சொல்லுங்கள்.", "ஒவ்வொன்றையும் எந்த விலைக்கு விற்றீர்கள்?"],
        "clarify_quantity": ["எத்தனை விற்றீர்கள் அல்லது வாங்கினீர்கள்?", "அதன் அளவைச் சொல்லுங்கள்.", "எவ்வளவு விற்றது அல்லது வாங்கியது?"],
        "clarify_amount": ["செலுத்திய மொத்தத் தொகை என்ன?", "அந்தத் தொகையைச் சொல்லுங்கள்.", "மொத்தம் எவ்வளவு செலுத்தினீர்கள்?"],
        "clarify_again": ["இந்த விவரம் இன்னும் தெளிவாகவில்லை. எண்ணை மட்டும் சொல்லுங்கள்.", "அந்த விலை அல்லது அளவை மீண்டும் சொல்ல முடியுமா?", "ஒரு எண்ணை மட்டும் சொல்லிப் பாருங்கள்."],
        "confirm": ["நான் கேட்ட விவரங்கள் சரியா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.", "இந்தப் படத்தில் உள்ள விற்பனை மற்றும் செலவு சரியா? ஆம் அல்லது இல்லை.", "நான் சரியாகக் கேட்டேனா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்."],
        "no_discard": ["சரி, இந்த விவரங்களைச் சேமிக்கவில்லை. மீண்டும் சொல்லுங்கள்.", "பரவாயில்லை. இந்தப் பதிவு நீக்கப்பட்டது. மீண்டும் சொல்லிப் பாருங்கள்.", "சரி. எதையும் சேமிக்கவில்லை. விவரங்களை மீண்டும் சொல்லுங்கள்."],
        "insight_prompt": ["இந்தப் பதிவில் உங்களுக்கு எந்தப் பகுதியைப் பற்றி பேசுவது முக்கியமாகத் தோன்றுகிறது?", "இதைப் பற்றி இன்னும் ஏதாவது தெரிந்துகொள்ள விரும்புகிறீர்களா?", "இந்த வணிக விஷயத்தில் இப்போது எது உங்கள் கவனத்தில் இருக்கிறது?"],
        "insight": ["பதிவுகள் காட்டுவது இதுதான்: {detail}", "நீங்கள் உறுதிப்படுத்திய பதிவுகளிலிருந்து: {detail}", "உங்கள் வணிகப் பதிவுகள் சொல்வது: {detail}"],
        "followup_prompt": ["இதில் உங்களுக்கு இப்போது எது அதிகம் கவலையாக இருக்கிறது?", "இந்தப் பதிவைப் பற்றி இன்னும் என்ன பேசலாம்?", "நாம் அடுத்து எந்தப் பகுதியைப் பார்க்கலாம்?"],
        "why": ["இந்த விளக்கம் பதிவிட்ட விற்பனை மற்றும் செலவுகளை ஒப்பிட்டது. தேவையெனில் பதிவுகளைப் பார்க்கலாம்.", "நான் சேமித்த வணிகப் பதிவுகளை ஒப்பிட்டே இதைச் சொன்னேன். முடிவு உங்களுடையது.", "இந்தக் கருத்து பதிவுகளில் உள்ள விற்பனை மற்றும் செலவு விவரங்களிலிருந்து வந்தது."],
        "ask_delta": ["ஒவ்வொன்றின் விலையை எவ்வளவு மாற்றிப் பார்க்க விரும்புகிறீர்கள்?", "ஒரு பொருளுக்கு எவ்வளவு விலை மாற்றம் என்று சொல்லுங்கள்.", "விற்கும் ஒவ்வொன்றின் விலையில் எவ்வளவு மாற்றம் என்று கூறுங்கள்."],
        "what_if": ["ஒரு அலகின் விலையை {delta} மாற்றி, அதே அளவு விற்றதாகக் கொண்டால், வருவாய் {new_revenue} ஆகும். வாடிக்கையாளர் தேவை மாறுமா என்பதை இது கணக்கிடாது.", "ஒரு விற்பனை அலகுக்கு {delta} மாற்றம் செய்து, விற்பனை அளவு மாறவில்லை என்றால், கணக்கிட்ட வருவாய் {new_revenue}. தேவை எப்படி மாறும் என்று இது கூறாது.", "விற்பனை அளவு அதேபடி இருக்கும் என்ற கருதுகோளில், ஒவ்வொன்றின் விலையில் {delta} மாற்றம் செய்தால் வருவாய் {new_revenue}. இது தேவையைப் பற்றிய கணிப்பு அல்ல."],
        "what_if_unknown": ["இந்த விற்பனைக்கான அளவு இன்னும் பதிவாகவில்லை. அதைச் சொன்னால், விலை மாறினால் வருவாய் எப்படி மாறும் என்று கணக்கிடலாம்.", "எத்தனை பொருட்கள் விற்றீர்கள் என்ற தகவல் இல்லை. அளவு தெரியுமா?", "விற்பனை அளவு கிடைத்ததும், அதே அளவு விற்பனை என்ற கணிப்பில் வருவாய் மாற்றத்தைக் கணக்கிடலாம்."],
        "what_to_do": ["நாளை விற்பனை, செலவைப் பதிவு செய்யலாம் அல்லது வாங்கும் விலையைச் சரிபார்க்கலாம். இரண்டுக்கும் உங்கள் நேரம் தேவை; அதன் மதிப்பை நான் கணிக்க முடியாது. முடிவு உங்களுடையது.", "ஒரு தேர்வு: நாளைய விற்பனையைப் பதிவு செய்யுங்கள். மற்றொரு தேர்வு: வாங்கும் விலையைப் பாருங்கள். இரண்டுக்கும் நேரம் தேவை; செலவை நான் ஊகிக்க மாட்டேன்.", "நீங்கள் விரும்பினால் பதிவைத் தொடரலாம் அல்லது வாங்கும் விலையைப் பார்க்கலாம். இவற்றுக்கு நேரம் தேவை; அதன் மதிப்பை நான் ஊகிக்க மாட்டேன். தேர்வு உங்களுடையது."],
        "other": ["இந்த விவரத்தைச் சரிபார்க்க முடியவில்லை. மீண்டும் சொல்லுங்கள்.", "இந்தத் தகவலை உறுதிப்படுத்த முடியவில்லை. மீண்டும் முயற்சிக்கவும்.", "இந்த விவரத்தை மீண்டும் சொல்ல முடியுமா?"],
        "talk": ["மனித உதவி இன்னும் இணைக்கப்படவில்லை. தயவுசெய்து உங்கள் உள்ளூர் ஆதரவு நபரைத் தொடர்புகொள்ளுங்கள்.", "இங்கு நேரடி மனிதர் இல்லை. நம்பகமான உள்ளூர் உதவியாளரை அணுகுங்கள்.", "மனிதருடன் பேசும் வசதி இன்னும் இல்லை. உங்கள் வழக்கமான ஆதரவு நபரிடம் பேசுங்கள்."],
        "close": ["நாளைக்கு ஒரு எளிய செயல்: வணிக நாள் முடிந்ததும் விற்பனையைப் பதிவு செய்யுங்கள். நேரம் தேவை; முடிவு உங்களுடையது.", "நாளை விற்பனை அல்லது செலவைப் பதிவு செய்யலாம். நேரத்தின் மதிப்பை நான் கணிக்க மாட்டேன்; செய்வதா வேண்டாமா என்பது உங்கள் முடிவு.", "நாளைக்கு ஒரு தேர்வு: வணிகப் பதிவைத் தொடருங்கள். நேரம் தேவைப்படும்; முடிவு உங்களுடையது."],
        "safe_fallback": ["சரி, இதைப் பற்றி பேசலாம். உங்களுக்கு முக்கியமாகத் தோன்றுவது எது?", "நான் கேட்கிறேன். எந்தப் பகுதியிலிருந்து தொடங்கலாம்?", "உங்கள் மனதில் இருப்பதைச் சொல்லுங்கள்; அங்கிருந்து சேர்ந்து பார்க்கலாம்."],
    },
    "te-IN": {
        "greeting": ["నమస్కారం, నేను సాఖ్, కృత్రిమ మేధస్సు వ్యాపార భాగస్వామిని. ఈరోజు అమ్మకాలు ఎలా ఉన్నాయి?", "నమస్కారం, నేను సాఖ్, కృత్రిమ మేధస్సు వ్యాపార భాగస్వామిని. ఈరోజు వ్యాపారంలో ఏమైంది?", "నేను సాఖ్, కృత్రిమ మేధస్సు వ్యాపార భాగస్వామిని. ఈరోజు అమ్మకాలు లేదా మీ మనసులో ఉన్న నిర్ణయం గురించి చెప్పండి."],
        "thread_dues": ["నేను సాఖ్, ఒక కృత్రిమ మేధస్సు సహాయకుడిని. గతసారి కస్టమర్ నుంచి రావాల్సిన బాకీని నమోదు చేశాం. అది వచ్చిందా?", "నేను సాఖ్, కృత్రిమ మేధస్సు. ముందు ఒక వ్యాపార బాకీ ఉంది. అది చెల్లించారా?", "నేను సాఖ్ అనే కృత్రిమ మేధస్సు సహాయకుడిని. ముందు చెప్పిన వ్యాపార బాకీ అందిందా?"],
        "thread_action": ["నేను సాఖ్, ఒక కృత్రిమ మేధస్సు సహాయకుడిని. గతసారి ఒక వ్యాపార పనిని ఎంచుకున్నాం. అది చేయగలిగారా?", "నేను సాఖ్, కృత్రిమ మేధస్సు. ముందు మాట్లాడిన వ్యాపార పనిని ప్రయత్నించారా?", "నేను సాఖ్ అనే కృత్రిమ మేధస్సు సహాయకుడిని. గతసారి అనుకున్న వ్యాపార పని జరిగిందా?"],
        "thread_followup": ["ఈరోజు మీ వ్యాపారం ఎలా సాగింది?", "ఈరోజు అమ్మకాలు లేదా ఖర్చులు ఎలా ఉన్నాయి?", "ఈరోజు వ్యాపారంలో ఏమైంది?"],
        "how_today": ["సరే. ఈరోజు వ్యాపారంలో ఏమైంది?", "ఈరోజు అమ్మకాలు లేదా ఖర్చులు చెప్పండి.", "ఈరోజు వ్యాపారం ఎలా సాగింది?"],
        "empty": ["ఒక అమ్మకం లేదా ఖర్చు చెప్పండి. మళ్లీ ప్రయత్నిద్దాం.", "ఒక అమ్మకం లేదా ఖర్చు వివరాన్ని చెప్పండి.", "వ్యాపారంలో జరిగిన ఒక విషయాన్ని చెప్పండి."],
        "clarify_price": ["అమ్మిన ఒక్కో వస్తువు ధర ఎంత?", "ఒక్కో వస్తువు అమ్మకపు ధర చెప్పండి.", "ఒక్కోదాన్ని ఎంతకు అమ్మారు?"],
        "clarify_quantity": ["ఎన్ని అమ్మారు లేదా కొన్నారు?", "దాని పరిమాణం చెప్పండి.", "ఎంత అమ్మారు లేదా కొన్నారు?"],
        "clarify_amount": ["చెల్లించిన మొత్తం ఎంత?", "ఆ మొత్తాన్ని చెప్పండి.", "మొత్తంగా ఎంత చెల్లించారు?"],
        "clarify_again": ["ఈ వివరాలు ఇంకా స్పష్టంగా లేవు. సంఖ్య మాత్రమే చెప్పండి.", "ఆ ధర లేదా పరిమాణం మళ్లీ చెప్పగలరా?", "ఒక సంఖ్య మాత్రమే చెప్పి చూడండి."],
        "confirm": ["నేను విన్న వివరాలు సరైనవా? అవును లేదా కాదు అని చెప్పండి.", "ఈ చిత్రంలో ఉన్న అమ్మకం, ఖర్చు వివరాలు సరైనవా? అవును లేదా కాదు.", "నేను సరిగ్గా విన్నానా? అవును లేదా కాదు అని చెప్పండి."],
        "no_discard": ["సరే, ఈ వివరాలను భద్రపరచలేదు. మళ్లీ చెప్పండి.", "పర్లేదు. ఈ నమోదు తొలగించబడింది. మళ్లీ చెప్పండి.", "సరే. ఏదీ భద్రపరచలేదు. వివరాలు మళ్లీ చెప్పండి."],
        "insight_prompt": ["ఈ నమోదులో మీకు ఏ విషయం గురించి మాట్లాడటం ముఖ్యం అనిపిస్తోంది?", "దీని గురించి ఇంకేమైనా తెలుసుకోవాలనుకుంటున్నారా?", "ఈ వ్యాపార విషయంలో ఇప్పుడు మీ దృష్టిలో ఏది ఉంది?"],
        "insight": ["నమోదులు ఇలా చూపిస్తున్నాయి: {detail}", "మీరు నిర్ధారించిన నమోదుల ప్రకారం: {detail}", "మీ వ్యాపార నమోదులు చెప్పేది: {detail}"],
        "followup_prompt": ["ఇందులో ఇప్పుడు మీకు ఏ విషయం ఎక్కువగా ఆలోచన కలిగిస్తోంది?", "ఈ నమోదులో ఇంకా ఏ విషయం గురించి మాట్లాడాలి?", "తర్వాత ఏ భాగాన్ని కలిసి చూడాలి?"],
        "why": ["ఈ వివరణ నమోదు చేసిన అమ్మకాలు, ఖర్చులను పోల్చింది. కావాలంటే ఆ నమోదులను చూడండి.", "భద్రపరిచిన వ్యాపార నమోదులను పోల్చి ఈ మాట చెప్పాను. నిర్ణయం మీదే.", "ఈ సూచన నమోదు చేసిన అమ్మకాలు, ఖర్చుల వివరాలపై ఆధారపడింది."],
        "ask_delta": ["ఒక్కో వస్తువు ధరను ఎంత మార్చి చూడాలనుకుంటున్నారు?", "ఒక్కో వస్తువుకు ఎంత ధర మార్పు అని చెప్పండి.", "అమ్మే ఒక్కో వస్తువు ధరలో ఎంత మార్పు చేయాలి?"],
        "what_if": ["ఒక్కో యూనిట్ ధరను {delta} మార్చి, అమ్మిన పరిమాణం అలాగే ఉంటే, లెక్కించిన ఆదాయం {new_revenue}. డిమాండ్ మారుతుందో ఇది చెప్పదు.", "అమ్మిన పరిమాణం మారలేదని అనుకుంటే, ఒక్కో అమ్మకపు యూనిట్ ధరలో {delta} మార్పుతో ఆదాయం {new_revenue}. ఇది డిమాండ్ అంచనా కాదు.", "అదే సంఖ్యలో అమ్మారని అనుకుంటే, ఒక్కో వస్తువు ధరను {delta} మార్చినప్పుడు ఆదాయం {new_revenue}. కస్టమర్ల డిమాండ్ గురించి ఇది చెప్పదు."],
        "what_if_unknown": ["ఈ అమ్మకానికి సంబంధించిన పరిమాణం ఇంకా నమోదు కాలేదు. అది చెబితే ధర మారితే ఆదాయం ఎలా మారుతుందో లెక్కించగలను.", "ఎన్ని వస్తువులు అమ్మారో సమాచారం లేదు. ఆ పరిమాణం గుర్తుందా?", "అమ్మిన పరిమాణం తెలిసిన తర్వాత, అదే పరిమాణం అమ్ముడవుతుందనే అంచనాతో ఆదాయ మార్పును లెక్కించగలను."],
        "what_to_do": ["రేపు అమ్మకాలు, ఖర్చులు నమోదు చేయవచ్చు లేదా కొనుగోలు ధర చూడవచ్చు. రెండింటికీ మీ సమయం అవసరం; దాని విలువను నేను అంచనా వేయలేను. నిర్ణయం మీదే.", "ఒక ఎంపిక: రేపటి అమ్మకాలు నమోదు చేయండి. మరో ఎంపిక: కొనుగోలు ధర చూడండి. రెండింటికీ సమయం పడుతుంది; ఖర్చును నేను ఊహించను.", "మీకు నచ్చితే నమోదులు కొనసాగించండి లేదా కొనుగోలు ధరను చూడండి. సమయం పడుతుంది; దాని విలువను నేను ఊహించను. ఎంపిక మీదే."],
        "other": ["ఈ వివరాలను నిర్ధారించలేకపోయాను. దయచేసి సంబంధిత వివరాన్ని మళ్లీ చెప్పండి.", "ఈ విషయాన్ని సరిగ్గా నిర్ధారించలేకపోయాను. మళ్లీ ప్రయత్నించండి.", "ఈ వివరాన్ని సరిచూసి మళ్లీ చెప్పండి."],
        "talk": ["ప్రత్యక్ష మానవ సహాయం ఇంకా అందుబాటులో లేదు. మీ స్థానిక సహాయకుడిని సంప్రదించండి.", "ఇక్కడ మనిషి సహాయకుడు లేరు. మీకు తెలిసిన స్థానిక సహాయకుడితో మాట్లాడండి.", "మనిషితో మాట్లాడే సదుపాయం ఇంకా కలపలేదు. మీ సాధారణ సహాయకుడిని సంప్రదించండి."],
        "close": ["రేపటి కోసం ఒక సులభమైన పని: వ్యాపారం ముగిసినప్పుడు అమ్మకాలను నమోదు చేయండి. సమయం పడుతుంది; నిర్ణయం మీదే.", "రేపు అమ్మకాలు లేదా ఖర్చులు నమోదు చేయవచ్చు. సమయం విలువను నేను అంచనా వేయను; చేయాలా వద్దా మీరే నిర్ణయించండి.", "రేపటి ఎంపిక: వ్యాపార నమోదును కొనసాగించండి. సమయం పడుతుంది; నిర్ణయం మీదే."],
        "safe_fallback": ["సరే, దీని గురించి మాట్లాడుకుందాం. మీకు ముఖ్యంగా అనిపిస్తున్నది ఏది?", "నేను వింటున్నాను. ఏ విషయం నుంచి మొదలుపెడదాం?", "మీ మనసులో ఉన్నది చెప్పండి; అక్కడి నుంచి కలిసి చూద్దాం."],
    },
    "en-IN": {
        "greeting": ["Hi, I'm Saakh, your AI business partner. Tell me about today's sales or a decision on your mind.", "Hello, I'm Saakh, your AI business partner. How did business go today?", "I'm Saakh, your AI business partner. What happened in business today?"],
        "thread_dues": ["I am Saakh, an AI assistant. Last time, we noted an unpaid customer amount. Has it been paid?", "I am Saakh, an artificial intelligence assistant. There was a business payment due earlier. Has it arrived?", "I am Saakh, an AI assistant. Was the earlier business amount owed to you paid?"],
        "thread_action": ["I am Saakh, an AI assistant. Last time, we chose a business task. Were you able to try it?", "I am Saakh, an artificial intelligence assistant. Did you try the business task we discussed?", "I am Saakh, an AI assistant. Did the business action we planned happen?"],
        "thread_followup": ["How was your business today?", "How were sales or expenses today?", "What happened in the business today?"],
        "how_today": ["All right. What happened in the business today?", "Tell me about today's sales or expenses.", "How did business go today?"],
        "empty": ["Please tell me one sale or expense. We can try again.", "Say one detail about a sale or expense.", "Tell me one thing that happened in the business."],
        "clarify_price": ["What was the price for each item sold?", "Please tell me the selling price per item.", "How much did you charge for each one?"],
        "clarify_quantity": ["How many did you sell or buy?", "Please tell me the quantity.", "What was the amount of the item bought or sold?"],
        "clarify_amount": ["What was the total amount paid?", "Please tell me that amount.", "How much did you pay in total?"],
        "clarify_again": ["I still need this detail. Please say the number by itself.", "Could you repeat that price or quantity?", "Please try saying only the number."],
        "confirm": ["Did I hear these details correctly? Please say yes or no.", "Are the sales and expenses in this picture right? Say yes or no.", "Did I get this right? Please say yes or no."],
        "no_discard": ["All right, I did not save these details. Please say them again.", "That is okay. I discarded this entry. Please try again.", "All right. Nothing was saved. Please tell me the details again."],
        "insight_prompt": ["What part of this record feels most important to talk through?", "Is there another detail you want to understand?", "What is on your mind about this business situation?"],
        "insight": ["Here is what the records show: {detail}", "From the entries you confirmed: {detail}", "Your business records show this: {detail}"],
        "followup_prompt": ["What feels most important to talk through now?", "Is there another part of the record you want to understand?", "What is on your mind about this?"],
        "why": ["This explanation compares the recorded sales and expenses. You can review those entries.", "I compared the business entries you recorded. The decision is yours.", "This reflection comes from the recorded sales and expenses."],
        "ask_delta": ["How much would you like to change the price per item?", "Tell me the price change per item to try.", "By how much should we change the selling price of each item?"],
        "what_if": ["If the price changes by {delta} per unit and the same number is sold, calculated revenue is {new_revenue}. This does not predict demand.", "Assuming the same number of units sold, a {delta} change per unit gives revenue of {new_revenue}. This is not a demand forecast.", "With the recorded sales quantity unchanged, a {delta} price change per unit gives revenue of {new_revenue}. Customer demand may change; this calculation does not estimate it."],
        "what_if_unknown": ["I do not have the recorded quantity for this sale yet. If you can share it, I can show how a price change would affect the recorded revenue.", "The number of items sold is missing, so I cannot work out the revenue change yet. Do you know the quantity?", "I am missing the sales quantity. Once we have it, I can calculate the revenue change with the same number of items."],
        "what_to_do": ["Tomorrow you could record sales and expenses or check a purchase price. Both take your time; I cannot price that time. The choice is yours.", "One option is to record tomorrow's sales. Another is to check a purchase price. Both take time; I will not guess their cost.", "You could continue the records or review a purchase price. Both take time, which I cannot estimate. You decide."],
        "other": ["I couldn't verify that detail. Please try it again.", "Please repeat the detail you want me to check.", "I couldn't confirm those figures. Please check them and try again."],
        "talk": ["Live human support is not connected yet. Please contact your local support person.", "There is no live person here yet. Please speak with someone you trust locally.", "A person is not connected through this page. Please contact your usual support person."],
        "close": ["One simple thing for tomorrow: record sales after the business day. It takes time; the choice is yours.", "Tomorrow you could record sales or expenses. I cannot price the time it takes; you decide whether to do it.", "One option for tomorrow is to continue the business record. It takes time; the choice is yours."],
        "safe_fallback": ["I hear you. What feels most important to talk through?", "I’m with you. Which part should we look at first?", "Tell me what’s on your mind, and we can work through it together."],
    },
}


def _template(act, language, session_id, state, **values):
    variants = TEMPLATES[language][act]
    seed = f"{session_id}:{state.get('turn_index', 0)}:{act}".encode("utf-8")
    index = int(hashlib.sha256(seed).hexdigest()[:8], 16) % len(variants)
    try:
        text = variants[index].format(**values)
    except KeyError:
        text = variants[index]
    basis = state.get("reply_basis") or {}
    if not insight.text_is_grounded(text, basis):
        LOG.warning("Mentor template rejected act=%s language=%s verifier_rule=number_basis",
                    act, language)
        return TEMPLATES[language]["other"][0]
    return text


def _parse_strict_json(value, required):
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict) or set(value) != set(required):
        raise ValueError("The structured response did not match its strict schema.")
    return value


_SMALL_NUMBERS = {
    "en-IN": {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
              "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10},
    "ta-IN": {"பூஜ்ஜியம்": 0, "ஒன்று": 1, "ஒரு": 1, "இரண்டு": 2, "ரெண்டு": 2,
              "மூன்று": 3, "நான்கு": 4, "ஐந்து": 5, "ஆறு": 6, "ஏழு": 7,
              "எட்டு": 8, "ஒன்பது": 9, "பத்து": 10},
    "te-IN": {"సున్నా": 0, "ఒకటి": 1, "ఒక": 1, "రెండు": 2, "మూడు": 3,
              "నాలుగు": 4, "ఐదు": 5, "ఆరు": 6, "ఏడు": 7, "ఎనిమిది": 8,
              "తొమ్మిది": 9, "పది": 10},
}


def _number_in_text(text, language):
    value = (text or "").strip().casefold()
    digit = re.search(r"[-+]?\d+(?:\.\d+)?", value)
    if digit:
        return float(digit.group())
    candidates = sorted(_SMALL_NUMBERS[language].items(), key=lambda pair: len(pair[0]), reverse=True)
    for word, number in candidates:
        if language == "en-IN":
            if re.search(r"(?<![A-Za-z])" + re.escape(word) + r"(?![A-Za-z])", value):
                return float(number)
        elif word in value:
            return float(number)
    return None


def _price_delta_in_text(text, language):
    number = _number_in_text(text, language)
    value = (text or "").casefold()
    if number is not None and any(
        word in value for word in ("lower", "decrease", "reduce", "குறைக்க", "குறைந்த", "తగ్గించ", "తక్కువ")
    ):
        return -abs(number)
    return number


def fill_one_missing_slot(answer, slot, *, filler=None, language="en-IN"):
    """Fill exactly one numeric slot from a short answer and validate strict JSON."""
    if filler is not None:
        raw = filler(answer, dict(slot))
    else:
        raw = {"field": slot["field"], "value": _number_in_text(answer, language)}
    try:
        value = _parse_strict_json(raw, {"field", "value"})
        if value["field"] != slot["field"]:
            return None
        number = value["value"]
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not isfinite(number):
            return None
        stated = _number_in_text(answer, language)
        if stated is None or float(stated) != float(number):
            return None
        return {"field": value["field"], "value": number}
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def classify_intent(text, language, *, classifier=None):
    """Classify into the fixed intent set and validate a strict JSON shape."""
    if classifier is not None:
        raw = classifier(text, language)
    else:
        value = (text or "").strip().casefold()
        if any(word in value for word in ("why", "ஏன்", "ఎందుకు")):
            intent = "why"
        elif any(word in value for word in ("price", "விலை", "ధర", "raise", "increase",
                                             "lower", "decrease", "reduce", "குறைக்க",
                                             "తగ్గించ", "రూపాయి")):
            intent = "what_if_price"
        elif any(word in value for word in ("what to do", "செய்ய", "ఏం చేయ", "suggest", "advice")):
            intent = "what_to_do"
        elif any(word in value for word in ("done", "finish", "முடி", "పూర్తి")):
            intent = "done"
        elif any(word in value for word in ("person", "human", "மனித", "மனிதர்", "మనిషి")):
            intent = "talk_to_person"
        else:
            intent = "other"
        delta = _price_delta_in_text(value, language) if intent == "what_if_price" else None
        raw = {"intent": intent, "delta": delta}
    try:
        result = _parse_strict_json(raw, {"intent", "delta"})
        delta = result["delta"]
        if result["intent"] not in INTENTS:
            return {"intent": "other", "delta": None}
        if delta is not None and (isinstance(delta, bool) or not isinstance(delta, (int, float)) or not isfinite(delta)):
            return {"intent": "other", "delta": None}
        if delta is not None:
            expected = _price_delta_in_text(text, language)
            if expected is None or float(expected) != float(delta):
                return {"intent": "other", "delta": None}
        if result["intent"] != "what_if_price" and delta is not None:
            return {"intent": "other", "delta": None}
        return result
    except (ValueError, TypeError, json.JSONDecodeError):
        return {"intent": "other", "delta": None}


def _yes_no(text, language):
    value = (text or "").strip().casefold().strip(".!?。؟ ")
    yes = {"en-IN": {"yes", "yeah", "correct", "right"},
           "ta-IN": {"ஆம்", "சரி", "ஆமாம்", "ஆமா"},
           "te-IN": {"అవును", "సరే", "అవునండి"}}
    no = {"en-IN": {"no", "nope", "wrong", "incorrect"},
          "ta-IN": {"இல்லை", "தவறு", "இல்ல"},
          "te-IN": {"కాదు", "వద్దు", "తప్పు", "లేదు"}}
    if value in yes[language] or value in {
        "save", "confirm", "yes save", "yes, save", "save it", "yes confirm",
        "సేవ్ చేయండి", "సేవ్ చెయ్యండి", "నమోదు చేయండి", "భద్రపరచండి", "సేవ్",
        "சேமிக்கவும்", "சேமி", "பதிவு செய்யுங்கள்",
    }:
        return True
    if value in no[language]:
        return False
    return None


def _missing_slots(facts):
    result = []
    for kind in ("sold", "spent", "owed_to_me", "dues_paid"):
        for index, fact in enumerate(facts.get(kind, [])):
            fields = []
            if kind == "sold":
                fields = [key for key in ("quantity", "unit_price") if fact.get(key) is None]
            elif kind == "spent":
                fields = [key for key in ("quantity", "amount") if fact.get(key) is None]
            elif fact.get("amount") is None:
                fields = ["amount"]
            for field in fields:
                if field in {"quantity", "unit_price", "amount"}:
                    result.append({"kind": kind, "index": index, "field": field})
    return result


def _ask_for_slot(slot, language, session_id, state):
    act = "clarify_price" if slot["field"] == "unit_price" else (
        "clarify_quantity" if slot["field"] == "quantity" else "clarify_amount"
    )
    return _template(act, language, session_id, state)


def _saved_ack(facts, language):
    labels = {
        "en-IN": {"sold": "sales", "spent": "expenses", "owed_to_me": "customer dues", "dues_paid": "dues payments"},
        "ta-IN": {"sold": "விற்பனை", "spent": "செலவுகள்", "owed_to_me": "வர வேண்டிய தொகைகள்", "dues_paid": "பாக்கி வசூல்கள்"},
        "te-IN": {"sold": "అమ్మకాలు", "spent": "ఖర్చులు", "owed_to_me": "రావాల్సిన బాకీలు", "dues_paid": "అందిన బాకీలు"},
    }[language]
    items = [label for kind, label in labels.items() if facts.get(kind)]
    joined = ", ".join(items)
    return {
        "en-IN": f"Saved your {joined}.",
        "ta-IN": f"உங்கள் {joined} பதிவு செய்யப்பட்டன.",
        "te-IN": f"మీ {joined} భద్రపరిచాను.",
    }[language]


def _usual_value(fact, kind, entries):
    item = (fact.get("item") or "").strip().casefold()
    values = []
    for row in entries:
        if row["entry_type"] != kind or (row.get("item") or "").strip().casefold() != item:
            continue
        if kind == "sold" and row.get("unit_price") is not None:
            values.append(float(row["unit_price"]))
        if kind == "spent" and row.get("amount") is not None and row.get("quantity"):
            values.append(float(row["amount"]) / float(row["quantity"]))
    values = sorted(value for value in values if value > 0)
    return values[len(values) // 2] if values else None


def _outlier(facts, entries):
    for kind in ("sold", "spent"):
        for fact in facts.get(kind, []):
            usual = _usual_value(fact, kind, entries)
            current = fact.get("unit_price") if kind == "sold" else (
                fact.get("amount") / fact.get("quantity")
                if fact.get("amount") is not None and fact.get("quantity") else None
            )
            if usual is not None and current is not None and current > 5 * usual:
                return {"kind": kind, "usual": usual, "current": current}
            item = (fact.get("item") or "").strip().casefold()
            prior_quantities = sorted(
                float(row["quantity"]) for row in entries
                if row["entry_type"] == kind
                and (row.get("item") or "").strip().casefold() == item
                and row.get("quantity") is not None and float(row["quantity"]) > 0
            )
            current_quantity = fact.get("quantity")
            if prior_quantities and current_quantity is not None:
                usual_quantity = prior_quantities[len(prior_quantities) // 2]
                if float(current_quantity) > 5 * usual_quantity:
                    return {"kind": kind, "usual": usual_quantity, "current": current_quantity,
                            "field": "quantity"}
    return None


def _today_india():
    from app.store import INDIA_TIME
    from datetime import datetime
    return datetime.now(INDIA_TIME).date()


def _opening_thread(founder_id):
    today = _today_india()
    entries = store.list_entries(founder_id)
    totals_by_person = {}
    for row in entries:
        person = (row.get("person") or "").strip().casefold()
        if row["entry_type"] == "owed_to_me":
            totals_by_person[person] = totals_by_person.get(person, 0) + (row.get("amount") or 0)
        elif row["entry_type"] == "dues_paid":
            totals_by_person[person] = totals_by_person.get(person, 0) - (row.get("amount") or 0)
    for thread in store.list_open_threads(founder_id):
        if thread["kind"] == "unpaid_dues":
            due_on = date.fromisoformat(thread["due_on"]) if thread.get("due_on") else today
            person = (thread["params"].get("person") or "").strip().casefold()
            if totals_by_person.get(person, 0) <= 0:
                store.close_open_thread(thread["id"], founder_id)
            elif due_on <= today:
                return thread
    return next((thread for thread in store.list_open_threads(founder_id)
                 if thread["kind"] == "suggested_action"), None)


def _response(session_id, stage, text, language, timings, *, audio="", chips=None,
              facts_pending=None, extra=None):
    result = {
        "session_id": session_id, "stage": stage, "reply_text": text,
        "audio_b64": audio, "chips": chips or [], "facts_pending": facts_pending,
        "timings_ms": timings, "language": language,
    }
    if extra:
        result.update(extra)
    return result


class _Voice:
    """Speaks sentences in order on its own thread, while later ones are still being written."""

    def __init__(self, turn, session_id, language, clients, timings, started, *, disclose=None, prefs=None):
        self._turn, self._session_id, self._language = turn, session_id, language
        self._clients, self._timings, self._started = clients, timings, started
        self._disclose = disclose  # True: introduce Saakh. False: never repeat it. None: text is final.
        self._introduction = names.with_assistant_name(rewriter.DISCLOSURE_TEXT[language], language, prefs or {})
        self._queue, self._done = queue.Queue(), threading.Event()
        self.sentences = []
        self._speaking = False
        self.speech = {"characters": 0, "audio_seconds": 0.0, "audio_chunks_returned": 0}
        threading.Thread(target=self._work, daemon=True).start()

    @property
    def text(self):
        return " ".join(self.sentences)

    def say_all(self, model, sentences):
        """Show a reply that is already complete as one event, and queue its sentences."""
        self._turn.check()
        self.sentences.extend(sentences)
        self._show(model)
        for sentence in sentences:
            self._speak(sentence)

    def _speak(self, sentence):
        for part in [sentence] if self._speaking else live.opening_clause(sentence):
            self._queue.put(part)
        self._speaking = True

    def _show(self, model):
        # Each event carries the whole reply so far, so the page only has to replace its text.
        self._turn.send({"type": "reply", "reply_text": self.text, "session_id": self._session_id,
                         "answered_by": model})

    def say(self, model, sentence):
        """Show a checked sentence and queue it for speech."""
        self._turn.check()
        if self._disclose is not None:
            disclosure = planner._has_disclosure(sentence, self._language)
            if self._disclose and not disclosure:
                self.sentences.append(self._introduction)
                self._speak(self.sentences[-1])
            elif disclosure and not self._disclose:
                return
            self._disclose = False
        self.sentences.append(sentence)
        self._show(model)
        self._speak(sentence)

    def wait_line(self, sentence):
        """Say a short line during a slow lookup. The page shows it until the answer replaces it."""
        self._turn.check()
        if self._disclose:
            self._disclose = False
            self.sentences.append(self._introduction)
            self._speak(self.sentences[-1])
        self._turn.send({"type": "reply", "reply_text": " ".join([*self.sentences, sentence]),
                         "session_id": self._session_id, "answered_by": None})
        self._speak(sentence)

    def _work(self):
        try:
            index = 0
            while (sentence := self._queue.get()) is not None:
                self._turn.check()
                part = tts.synthesize(sentence, language_code=self._language, client=self._clients.get("tts"))
                self._turn.check()
                self._turn.send({"type": "audio", "index": index, "audio_b64": part["audio_b64"]})
                if not index:
                    self._timings["first_audio"] = round((time.perf_counter() - self._started) * 1000)
                index += 1
                for key in self.speech:
                    self.speech[key] += part[key]
        except live.TurnCancelled:
            pass
        except Exception as exc:
            # The caller still gets the text, and is told why there is no voice.
            kind, status, reason = failures.classify(exc)
            kind = "service" if kind == "internal" else kind
            LOG.error("Speech synthesis failed kind=%s http=%s reason=%s", kind, status, reason)
            self._turn.send({"type": "speech_error", "kind": kind})
        finally:
            self._done.set()

    def close(self):
        """No more sentences will come. Safe to call twice."""
        self._queue.put(None)

    def finish(self):
        """Wait until everything has been spoken, unless the caller interrupts."""
        self.close()
        while not self._done.wait(0.05):
            self._turn.check()
        self._turn.check()
        return self.speech


def _speak(text, language, clients, timings, voice=None):
    started = time.perf_counter()
    if voice is None:
        speech = tts.synthesize(text, language_code=language, client=clients.get("tts"))
    else:
        speech = voice.finish()
    timings["tts"] = round((time.perf_counter() - started) * 1000)
    LOG.info("Mentor stage=tts language=%s elapsed_ms=%s", language, timings["tts"])
    return speech


def _known_business_state(founder_id, state, stage):
    entries = store.list_entries(founder_id)
    recent_entries = []
    for row in entries[-10:]:
        recent_entries.append({
            key: row.get(key) for key in (
                "entry_date", "entry_type", "item", "person", "quantity", "unit",
                "unit_price", "amount", "grade",
            ) if row.get(key) is not None
        })
    cash = store.latest_cash_position(founder_id)
    commitments = store.list_business_commitments(founder_id)
    return {
        "stage": stage,
        "confirmed_recent_entries": recent_entries,
        "current_business_cash": cash.get("amount") if cash else None,
        "open_business_commitments": [
            {key: row.get(key) for key in ("kind", "amount", "party", "description", "due_on")
             if row.get(key) is not None}
            for row in commitments[-10:]
        ],
        "latest_python_tool_results": state.get("last_planner_tool_results", {}),
        "latest_confirmed_insight_basis": state.get("basis", {}),
    }


def _friendly_fallback(language, pending_facts=None, *, require_disclosure=False, base=""):
    facts = pending_facts or {}
    sales = facts.get("sold") or []
    expenses = facts.get("spent") or []
    missing = _missing_slots(facts)
    sale_missing = [item["field"] for item in missing if item["kind"] == "sold"]
    if sales and expenses and {"quantity", "unit_price"}.issubset(set(sale_missing)):
        fallback = {
            "en-IN": "I heard the expense. Roughly how many tea cups did you sell, and what do you usually charge for one?",
            "ta-IN": "செலவைக் கேட்டேன். தோராயமாக எத்தனை தேநீர் குவளைகள் விற்றீர்கள், ஒவ்வொன்றுக்கும் வழக்கமாக என்ன விலை?",
            "te-IN": "ఖర్చును విన్నాను. సుమారుగా ఎన్ని టీ కప్పులు అమ్మారు, ఒక్కో కప్పుకు సాధారణంగా ఎంత తీసుకుంటారు?",
        }[language]
    elif sales and expenses and "unit_price" in sale_missing:
        fallback = {
            "en-IN": "I heard the sale and the expense. What do you usually charge for each cup?",
            "ta-IN": "விற்பனையையும் செலவையும் கேட்டேன். ஒவ்வொரு குவளைக்கும் வழக்கமாக என்ன விலை வாங்குவீர்கள்?",
            "te-IN": "అమ్మకం, ఖర్చు రెండూ విన్నాను. ఒక్కో కప్పుకు సాధారణంగా ఎంత తీసుకుంటారు?",
        }[language]
    elif sales and expenses and "quantity" in sale_missing:
        fallback = {
            "en-IN": "I heard the sale and the expense. About how many cups did you sell?",
            "ta-IN": "விற்பனையையும் செலவையும் கேட்டேன். தோராயமாக எத்தனை குவளைகள் விற்றீர்கள்?",
            "te-IN": "అమ్మకం, ఖర్చు రెండూ విన్నాను. సుమారుగా ఎన్ని కప్పులు అమ్మారు?",
        }[language]
    elif base and not pending_facts:
        fallback = base
    elif any(facts.values()):
        fallback = {
            "en-IN": "I have these business details ready for you to confirm before saving.",
            "ta-IN": "இந்த வணிக விவரங்கள் சேமிப்பதற்கு முன் உங்கள் உறுதிப்படுத்தலுக்குத் தயாராக உள்ளன.",
            "te-IN": "ఈ వ్యాపార వివరాలు సేవ్ చేయడానికి మీ నిర్ధారణ కోసం సిద్ధంగా ఉన్నాయి.",
        }[language]
    else:
        fallback = {
            "en-IN": "I couldn't verify the details for this answer. Please try that again.",
            "ta-IN": "இந்தப் பதிலுக்கான விவரங்களைச் சரிபார்க்க முடியவில்லை. மீண்டும் முயற்சிக்கவும்.",
            "te-IN": "ఈ సమాధానానికి వివరాలను నిర్ధారించలేకపోయాను. దయచేసి మళ్లీ ప్రయత్నించండి.",
        }[language]
    return rewriter.ensure_ai_disclosure(fallback, language, required=require_disclosure)


_CLARIFY_INTERRUPT_CUES = {
    "en-IN": ("cash", "cash gap", "credit", "order", "supplier", "customer", "wedding",
              "hall", "payment", "pay", "accept", "advance", "should i", "should we"),
    "ta-IN": ("பணம்", "பண இடைவெளி", "கடன்", "ஆர்டர்", "வாடிக்கையாளர்", "திருமண", "மண்டப", "செலுத்த", "ஏற்க"),
    "te-IN": ("నగదు", "క్యాష్ గ్యాప్", "క్రెడిట్", "ఆర్డర్", "కస్టమర్", "పెళ్లి", "హాల్", "చెల్లించ", "అంగీకరించ"),
}


def _is_decision_request(text):
    value = (text or "").casefold()
    business = ("credit", "order", "cash gap", "supplier", "wedding", "ఆర్డర్", "క్రెడిట్",
                "నగదు", "పెళ్లి", "హాల్", "ஆர்டர்", "கடன்", "திருமண", "பண இடைவெளி")
    question = ("?", "should i", "can i", "accept", "అంగీకర", "తీసుకోవ", "ఏం చేయ",
                "ఏమి చేయ", "ஏற்க", "என்ன செய்ய", "எடுக்கலாமா", "అడగవచ్చా")
    return any(cue in value for cue in business) and any(cue in value for cue in question)


def _is_short_slot_answer(text, language):
    """Only treat a compact numeric answer as the answer to an old slot prompt."""
    value = (text or "").strip()
    if not value or len(value) > 72 or "?" in value or "؟" in value:
        return False
    if any(cue in value.casefold() for cue in _CLARIFY_INTERRUPT_CUES[language]):
        return False
    if len(re.findall(r"(?<!\w)[+-]?\d+(?:[.,]\d+)?(?!\w)", value)) > 1:
        return False
    if len(value.split()) > 8:
        return False
    return _number_in_text(value, language) is not None


def _is_social_smalltalk(text, language):
    """Recognize only exact short greetings/thanks so extraction can be skipped safely."""
    value = (text or "").strip().casefold().replace("’", "'").replace("'", "")
    if not value or re.search(r"\d|₹|\b(?:rs\.?|rupees?)\b", value):
        return False
    value = re.sub(r"[^\w\s]", " ", value)
    value = " ".join(value.split())
    phrases = {
        "en-IN": {
            "hi", "hello", "hey", "how are you", "how are you doing", "hi how are you",
            "hi how are you doing", "hello how are you", "hello how are you doing",
            "hey how are you doing", "how is it going",
            "hows it going", "good morning", "good afternoon", "good evening", "thanks",
            "thank you", "im good", "im fine", "im doing well", "okay", "ok",
        },
        "ta-IN": {
            "வணக்கம்", "நன்றி", "சரி", "எப்படி இருக்கிறீர்கள்", "எப்படி இருக்கீங்க",
            "நன்றாக இருக்கிறேன்", "நல்லா இருக்கேன்",
        },
        "te-IN": {
            "నమస్కారం", "ధన్యవాదాలు", "సరే", "ఎలా ఉన్నారు", "బాగున్నాను", "బాగున్నా",
        },
    }
    return value in phrases.get(language, set())


def _introduced(state, language):
    """True once this session has said that Saakh is an AI."""
    if "ai_introduced" in state:
        return bool(state["ai_introduced"])
    return state.get("turn_index", 0) > 0 or any(
        item.get("role") == "assistant" and planner._has_disclosure(item.get("content", ""), language)
        for item in state.get("conversation_history", []) if isinstance(item, dict))


def _finish_reply(session_id, founder_id, language, stage, state, text, clients, timings,
                  *, response_stage=None, facts_pending=None, extra=None, use_planner=True,
                  engine_meta=None, voice=None, verbatim=False):
    extra = dict(extra or {})
    turn_started = state.get("_turn_started_perf", time.perf_counter())
    turn_usage = dict(state.get("_turn_usage", {}))
    previous_turn_index = state.get("turn_index", 0)
    user_message = extra.get("transcript") if isinstance(extra.get("transcript"), str) else ""
    history_limit = 24 if clients.get("brain") == "agent" else planner.HISTORY_MESSAGE_LIMIT
    prior_history = list(state.get("conversation_history", []))[-history_limit:]
    state["ai_introduced"] = _introduced(state, language)
    first_turn_intro = not bool(state["ai_introduced"])
    require_disclosure = first_turn_intro or planner.user_asks_about_ai(user_message, language)
    planner_result = None
    planner_tool_results = {}
    planner_checks = []
    verifier_status = "fallback" if use_planner else "verified"
    rewrite_status = ("skipped_en" if language == "en-IN" else
                      "fallback" if use_planner else "direct_native")
    if engine_meta:
        verifier_status = engine_meta["verifier_result"]
        rewrite_status = ("skipped_en" if language == "en-IN" else
                          "fallback" if verifier_status == "fallback" else "direct_native")
        planner_tool_results = engine_meta.get("tool_results", {})
        whatsapp_draft = extra.get("whatsapp_draft")
    advice_packet = None
    whatsapp_draft = None

    # Opening an empty call is a fixed greeting. Avoid a model request and
    # prevent the model from replacing the opener with an unrelated answer.
    is_opening_greeting = response_stage == "OPEN" and not user_message.strip()
    if use_planner and not is_opening_greeting and (clients.get("planner") is not None or clients.get("planner_enabled")):
        known_state = _known_business_state(founder_id, state, stage)
        tool_grounding_text = json.dumps({
            "current_user_message": user_message,
            "known_business_state": known_state,
        }, ensure_ascii=False)
        grounding_text = json.dumps({
            "current_user_message": user_message,
            "recent_conversation_for_reply_grounding": prior_history,
            "known_business_state": known_state,
        }, ensure_ascii=False)
        suspend_pending = bool(extra.get("suspend_pending_context"))
        pending = {} if suspend_pending else (
            facts_pending if facts_pending is not None else state.get("pending_facts")
        )
        offline_reply = _friendly_fallback(
            language, pending, require_disclosure=require_disclosure,
            base=text if not user_message.strip() else "",
        )
        planner_started = time.perf_counter()
        planner_result = planner.plan_advice(
            founder_id,
            language=language,
            user_request=user_message,
            offline_context={
                "stage": stage,
                "reply_basis": state.get("reply_basis", {}),
                "insight_text": state.get("insight_text"),
            },
            offline_reply=offline_reply,
            conversation_history=prior_history,
            current_state=known_state,
            pending_facts=pending,
            grounding_text=grounding_text,
            tool_grounding_text=tool_grounding_text,
            require_disclosure=require_disclosure,
            first_turn_intro=first_turn_intro,
            client=clients.get("planner"),
        )
        usage_meter.add_token_usage(
            turn_usage,
            planner_result.get("usage", usage_meter.empty_token_usage()),
        )
        turn_usage["retries"] = int(turn_usage.get("retries", 0)) + int(
            planner_result.get("retries", 0) or 0
        )
        timings["planner"] = max(
            planner_result.get("latency_ms", 0),
            round((time.perf_counter() - planner_started) * 1000),
        )
        verifier_status = planner_result["verifier_status"]
        planner_tool_results = planner_result.get("tool_results", {})
        planner_checks = planner_result.get("verifier_checks", [])
        LOG.info("Mentor stage=planner founder_id=%s verifier_status=%s elapsed_ms=%s",
                 founder_id, verifier_status, timings["planner"])
        if verifier_status == "verified":
            text = planner_result["packet"]["spoken_reply"]
            generic = ("మీ వ్యాపారంలో ఇప్పుడు ఏ విషయం ముఖ్యమో", "cash flow or other challenges",
                       "what is important in your business", "cash flow or other challenge",
                       "உங்கள் வணிகத்தில் இப்போது எந்த விஷயம் முக்கிய")
            if any(phrase in (text or "").casefold() for phrase in generic):
                LOG.warning("Mentor reply replaced rule=generic_question stage=%s", stage)
                text = _friendly_fallback(language, pending)
                verifier_status = "fallback"
            if not text:
                LOG.warning("Mentor planner reply suppressed stage=%s reason=empty_after_disclosure_cleanup",
                            stage)
                text = offline_reply
                verifier_status = "fallback"
            else:
                advice_packet = dict(planner_result["packet"])
                advice_packet["spoken_reply"] = text
            rewrite_status = ("skipped_en" if language == "en-IN" else "direct_native") if verifier_status == "verified" else (
                "skipped_en" if language == "en-IN" else "fallback"
            )
            draft_result = planner_tool_results.get("draft_message")
            whatsapp_draft = draft_result.get("message") if isinstance(draft_result, dict) else None
        else:
            LOG.warning("Mentor planner fallback stage=%s reason=%s pending_context_suspended=%s",
                        stage, planner.rule_only(planner_result.get("failure_reason")),
                        suspend_pending)
            text = planner_result.get("packet", {}).get("spoken_reply") or offline_reply
        state["last_planner_tool_results"] = planner_tool_results
        state["planner_status"] = verifier_status
        state["planner_failure_reason"] = planner_result.get("failure_reason")

    if voice is not None:
        # Already checked, shown and being spoken, so the record must be exactly those sentences.
        if not voice.sentences:
            voice.say(None, TEMPLATES[language]["safe_fallback"][0])
        text = voice.text
        state["ai_introduced"] = True
    elif verbatim:  # A fixed line that says all it needs to, including any introduction.
        pass
    elif require_disclosure:
        text = rewriter.ensure_ai_disclosure(text, language, required=True)
        state["ai_introduced"] = True
    else:
        text = planner.remove_unrequested_ai_disclosure(text, language)
        if not text:
            text = TEMPLATES[language]["safe_fallback"][0]
    state["turn_index"] = previous_turn_index + 1
    history = prior_history
    if user_message.strip():
        history.append({"role": "user", "content": user_message.strip()})
    history.append({"role": "assistant", "content": text})
    state["conversation_history"] = history[-history_limit:]
    state["verifier_status"] = verifier_status
    state["rewrite_status"] = rewrite_status
    session_timings = dict(state.get("timings_ms", {}))
    for key, value in timings.items():
        if key != "total":
            session_timings[key] = session_timings.get(key, 0) + value
    state["timings_ms"] = session_timings
    state.pop("_turn_usage", None)
    state.pop("_turn_started_perf", None)
    store.update_conversation_session(session_id, founder_id, language, stage, state)
    if clients.get("brain") == "agent" and user_message.strip():
        memory.add_to_call(founder_id, session_id, language, user_message.strip(), text)
    if clients.get("turn"):
        clients["turn"].check()
        if voice is None:
            voice = _Voice(clients["turn"], session_id, language, clients, timings, turn_started)
            voice.say_all((engine_meta or {}).get("answered_by"), live.split_sentences(text))
    speech = _speak(text, language, clients, timings, voice)
    session_timings["tts"] = session_timings.get("tts", 0) + timings.get("tts", 0)
    session_timings["total"] = round(sum(value for key, value in session_timings.items() if key != "total"))
    state["timings_ms"] = session_timings

    stt_audio_seconds = turn_usage.get("stt_audio_seconds")
    tts_audio_seconds = float(speech.get("audio_seconds", 0) or 0)
    call_audio_seconds = (float(stt_audio_seconds or 0) + tts_audio_seconds)
    if call_audio_seconds <= 0:
        call_audio_seconds = max((time.perf_counter() - turn_started), 0.001)
    estimated_cost, breakdown = usage_meter.estimate_turn_cost(
        stt_audio_seconds=stt_audio_seconds,
        tts_characters=speech.get("characters", 0),
        input_tokens=turn_usage.get("input_tokens", 0),
        cached_input_tokens=turn_usage.get("cached_input_tokens", 0),
        output_tokens=turn_usage.get("output_tokens", 0),
    )
    if engine_meta and engine_meta.get("provider") == "gemini":
        from app.config import GEMINI_INPUT_INR_PER_MILLION, GEMINI_OUTPUT_INR_PER_MILLION
        llm_cost = (turn_usage.get("input_tokens", 0) * GEMINI_INPUT_INR_PER_MILLION
                    + turn_usage.get("output_tokens", 0) * GEMINI_OUTPUT_INR_PER_MILLION) / 1_000_000
        breakdown["llm_inr"] = round(llm_cost, 6)
        estimated_cost = round(breakdown["stt_inr"] + breakdown["tts_inr"] + llm_cost, 6)
    cost_history = list(state.get("cost_history", []))
    cost_history.append({"cost_inr": estimated_cost, "duration_seconds": call_audio_seconds})
    state["cost_history"] = cost_history[-20:]
    rolling_rate = usage_meter.rolling_rate_per_minute(state["cost_history"])
    cost_estimate = {
        "estimated_inr": estimated_cost,
        "rate_inr_per_minute": rolling_rate,
        "stt_audio_seconds": round(float(stt_audio_seconds), 3)
        if stt_audio_seconds is not None else None,
        "call_audio_seconds": round(call_audio_seconds, 3),
        "llm_input_tokens": turn_usage.get("input_tokens", 0),
        "llm_cached_input_tokens": turn_usage.get("cached_input_tokens", 0),
        "llm_output_tokens": turn_usage.get("output_tokens", 0),
        "llm_usage_estimated": bool(turn_usage.get("estimated", False)),
        "tts_characters": int(speech.get("characters", 0) or 0),
        "retries": int(turn_usage.get("retries", 0) or 0),
        "breakdown_inr": breakdown,
        "basis": "published_payg_rates_and_recorded_audio_duration",
    }
    turn_timings = {
        **{key: value for key, value in timings.items() if key != "total"},
        "stt_ms": int(timings.get("stt", 0) or 0),
        "extract_ms": int(timings.get("extract", 0) or 0),
        "plan_ms": int(timings.get("planner", 0) or 0),
        "rewrite_ms": int(timings.get("rewrite", 0) or 0),
        "tts_ms": int(timings.get("tts", 0) or 0),
        "total_ms": round((time.perf_counter() - turn_started) * 1000),
    }
    if engine_meta and "agent_ms" in engine_meta:
        turn_timings["agent_ms"] = engine_meta["agent_ms"]
        turn_timings["agent_rounds"] = engine_meta["agent_rounds"]
    LOG.info(
        "Mentor turn timings_ms stt_ms=%s extract_ms=%s plan_ms=%s rewrite_ms=%s tts_ms=%s total_ms=%s",
        turn_timings["stt_ms"], turn_timings["extract_ms"], turn_timings["plan_ms"],
        turn_timings["rewrite_ms"], turn_timings["tts_ms"], turn_timings["total_ms"],
    )
    LOG.info(
        "Mentor turn usage stt_audio_seconds=%s llm_input_tokens=%s llm_cached_input_tokens=%s "
        "llm_output_tokens=%s tts_characters=%s retries=%s llm_usage_estimated=%s "
        "estimated_cost_inr=%.6f rolling_rate_inr_per_minute=%.6f",
        cost_estimate["stt_audio_seconds"], cost_estimate["llm_input_tokens"],
        cost_estimate["llm_cached_input_tokens"], cost_estimate["llm_output_tokens"],
        cost_estimate["tts_characters"], cost_estimate["retries"],
        cost_estimate["llm_usage_estimated"], estimated_cost, rolling_rate,
    )
    store.update_conversation_session(session_id, founder_id, language, stage, state)
    response_stage = response_stage or stage
    return _response(session_id, response_stage, text, language, turn_timings,
                     audio=speech.get("audio_b64", ""), facts_pending=facts_pending,
                     chips=_chips(response_stage, language, facts_pending, state),
                     extra={**extra,
                            "estimated_cost_inr": estimated_cost,
                            "cost_estimate": cost_estimate,
                            "verifier_status": verifier_status,
                            "verifier_checks": planner_checks,
                            "rewrite_status": rewrite_status,
                            "audio_chunks_b64": speech.get("audio_chunks_b64", []),
                            "audio_chunks_returned": speech.get("audio_chunks_returned", 0),
                            "advice_packet": advice_packet,
                            "planner_tool_results": planner_tool_results,
                            "whatsapp_draft": whatsapp_draft})


def _chips(stage, language, facts_pending, state):
    choices = {
        "en-IN": {"yes": "Yes", "no": "No", "why": "Why", "what_if": "What if I raise the price", "what_to_do": "What should I do", "done": "Done", "talk": "Talk to a person"},
        "ta-IN": {"yes": "ஆம்", "no": "இல்லை", "why": "ஏன்?", "what_if": "விலையை உயர்த்தினால்?", "what_to_do": "என்ன செய்யலாம்?", "done": "முடிந்தது", "talk": "ஒருவரிடம் பேசவும்"},
        "te-IN": {"yes": "అవును", "no": "కాదు", "why": "ఎందుకు?", "what_if": "ధర పెంచితే?", "what_to_do": "ఏం చేయాలి?", "done": "ముగించు", "talk": "మనిషితో మాట్లాడండి"},
    }[language]
    if state.get("draft_pending"):
        keys = ("yes", "no")
    elif facts_pending:
        save = {"en-IN": "Save these details", "ta-IN": "இந்த விவரங்களைச் சேமி",
                "te-IN": "ఈ వివరాలు సేవ్ చేయి"}[language]
        return [{"id": "save", "text": save}, {"id": "no", "text": choices["no"]}]
    elif state.get("open_thread_id"):
        keys = ("yes", "no")
    elif stage == "CONFIRM" and facts_pending:
        keys = ("yes", "no")
    elif stage in {"FOLLOW-UP", "INSIGHT"}:
        keys = ("why", "what_if", "what_to_do", "done", "talk")
    else:
        keys = ()
    return [{"id": key, "text": choices[key]} for key in keys]


def _new_state():
    return {"clarify_count": 0, "followup_count": 0, "turn_index": 0,
            "ai_introduced": False,
            "pending_facts": None, "pending_transcript": None, "pending_slot": None,
            "open_thread_id": None, "awaiting_delta": False, "reply_basis": {}}


def _erase_by_voice(founder_id, session_id, language, state, transcript, clients, timings):
    """Handle "delete everything" and the answer to its confirmation. None when the turn is about something else."""
    reply = None
    if state.pop("erase_asked", False):
        said = erase.answer(transcript)
        if said == "yes":
            fresh = store.start_fresh(founder_id)
            new_state = {**_new_state(), "ai_introduced": True, "first_call": True, "awaiting_name": "user_name", **{key: state[key] for key in ("_turn_started_perf", "_turn_usage")}}
            new_session = store.create_conversation_session(fresh["id"], language, "LISTEN", new_state)
            if clients.get("turn"):
                clients["turn"].send({"type": "session", "session_id": new_session})
            LOG.info("A persona was wiped on a confirmed spoken request.")
            # The words of the request itself are not kept either.
            return _finish_reply(new_session, fresh["id"], language, "LISTEN", new_state, erase.DONE[language],
                                 clients, timings, use_planner=False, verbatim=True,
                                 extra={"persona_reset": True, "slug": fresh["slug"]})
        reply = erase.KEPT[language] if said == "no" else None
    if reply is None and erase.is_request(transcript):
        state["erase_asked"] = True
        reply = erase.ASK[language]
    if reply is None:
        return None
    return _finish_reply(session_id, founder_id, language, "LISTEN", state, reply, clients, timings, use_planner=False, verbatim=True,
                         facts_pending=state.get("pending_facts"), extra={"transcript": transcript})


def _preferences_by_voice(founder_id, session_id, language, state, transcript, clients, timings):
    """Apply what the owner asks about how Saakh talks, and answer if nothing else was said.

    Returns the finished reply or None, and the names of the preferences that changed.
    """
    awaiting = state.pop("awaiting_name", None)
    prefs = memory.preferences(founder_id)
    found = preferences.understand(transcript, prefs, expecting=awaiting)
    changes = found.changes if found else {}
    if changes:
        prefs = memory.save_preferences(founder_id, changes)
        LOG.info("Preferences changed: %s", ", ".join(sorted(changes)))
    reply = None
    if preferences.asks_if_ai(transcript):
        reply = preferences.i_am_ai(prefs, language)
        state["ai_introduced"] = True
    elif household.asks(transcript):
        reply = household.REPLY[language]
    elif found and found.whole:
        met = state.get("first_call") and state.get("turn_index", 0) < 3
        reply = " ".join(filter(None, [
            preferences.confirmation(changes, prefs, language, met=met) if changes else "",
            preferences.ASK[found.ask][language] if found.ask else ""]))
        if found.ask in ("user_name", "assistant_name"):
            state["awaiting_name"] = found.ask
    if reply is None:
        return None, sorted(changes)
    if not _introduced(state, language):
        reply = names.with_assistant_name(rewriter.DISCLOSURE_TEXT[language], language, prefs) + " " + reply
        state["ai_introduced"] = True
    return _finish_reply(session_id, founder_id, language, "LISTEN", state, reply, clients, timings, use_planner=False,
                         verbatim=True, facts_pending=state.get("pending_facts"),
                         extra={"transcript": transcript, "preferences_changed": sorted(changes)}), sorted(changes)


def _greet(founder_id, session_id, language, state, clients, timings, transcript=""):
    """The opening of a call: introduce Saakh to a new owner once, and greet a known one by name."""
    line, awaiting = greetings.line(founder_id, language, state)
    state["ai_introduced"] = True
    if awaiting:
        state["awaiting_name"] = awaiting
    return _finish_reply(session_id, founder_id, language, "LISTEN", state, line, clients, timings, use_planner=False,
                         verbatim=True, facts_pending=state.get("pending_facts"), extra={"transcript": transcript})


def converse(founder, *, session_id=None, language=None, text=None, audio_path=None,
             channel="browser", mode=None, clients=None, slot_filler=None,
             intent_classifier=None, opening=None, stt_meta=None):
    """Advance one session step. No record is written until the founder confirms.

    opening is "silence" when the caller has not spoken since the call connected, and
    "speech" when they spoke before hearing the greeting. stt_meta carries the timing of
    a transcription that was made by an earlier request.
    """
    clients = clients or {}
    turn = clients.get("turn")
    founder_id = founder["id"]
    language = language or founder.get("language") or "ta-IN"
    get_language(language)
    timings = {}
    started = time.perf_counter()
    transcript = text.strip() if isinstance(text, str) else ""
    stt_audio_seconds = None
    if audio_path is not None:
        t0 = time.perf_counter()
        result = stt.transcribe_file(audio_path, mode=mode or get_language(language).default_stt_mode,
                                     language_code=language, client=clients.get("stt"), return_metadata=True)
        transcript = (result.get("transcript") if isinstance(result, dict) else result) or ""
        stt_audio_seconds = result.get("audio_seconds") if isinstance(result, dict) else None
        timings["stt"] = round((time.perf_counter() - t0) * 1000)
        LOG.info("Mentor stage=stt language=%s elapsed_ms=%s", language, timings["stt"])
        if not transcript.strip():
            raise stt.TranscriptionError("No speech was detected.")
        transcript = transcript.strip()
    elif stt_meta:
        timings["stt"] = stt_meta["stt_ms"]
        stt_audio_seconds = stt_meta["audio_seconds"]

    if turn and session_id:
        turn.hold(session_id)
    session = store.get_conversation_session(session_id, founder_id) if session_id else None
    if session is None or session["stage"] == "CLOSE":
        state = _new_state()
        if clients.get("brain") == "agent":
            met = memory.has_met(founder_id)
            state.update(ai_introduced=met, first_call=not met)  # Introduced once in a lifetime, not in every session.
        else:
            state["open_thread_id"] = (_opening_thread(founder_id) or {}).get("id")
        session_id = store.create_conversation_session(founder_id, language, "OPEN", state)
        session = {"id": session_id, "stage": "OPEN", "state": state}
    else:
        state = session["state"]
        if session["language"] != language:
            # Every reply and every continuation follows the newly selected language.
            session["language"] = language

    if turn:
        turn.hold(session_id)
        turn.send({"type": "session", "session_id": session_id})
    if opening == "speech":
        live.undo_opening(state)
    else:
        state.pop("opening", None)

    state["_turn_started_perf"] = started
    state["_turn_usage"] = {
        **usage_meter.empty_token_usage(),
        "retries": 0,
        "stt_audio_seconds": stt_audio_seconds,
    }

    stage = session["stage"]
    if opening:
        state.pop("erase_asked", None)  # A new call never inherits a half-made decision to delete.
    if opening and clients.get("brain") == "agent":
        from app import call_notes
        call_notes.catch_up(founder_id, clients)
    if opening == "silence" and not transcript:
        live.begin_opening(state)
        if clients.get("brain") == "agent":
            return _greet(founder_id, session_id, language, state, clients, timings)
        if stage != "OPEN":
            # A later call in the same session: greet briefly and keep pending work.
            return _finish_reply(session_id, founder_id, language, stage, state,
                                 live.RETURNING_GREETING[language], clients, timings,
                                 use_planner=False, facts_pending=state.get("pending_facts"))
    if clients.get("brain") == "agent" and opening == "speech" and live.is_plain_greeting(transcript):
        return _greet(founder_id, session_id, language, state, clients, timings, transcript)
    if opening == "speech" and live.is_plain_greeting(transcript):
        # Force the one-line introduction even if an earlier call already had it.
        state["ai_introduced"] = False
        return _finish_reply(session_id, founder_id, language,
                             "LISTEN" if stage == "OPEN" else stage, state,
                             live.GREETING_REPLY[language], clients, timings, use_planner=False,
                             facts_pending=state.get("pending_facts"),
                             extra={"transcript": transcript})
    if clients.get("brain") == "agent" and transcript:
        erased = _erase_by_voice(founder_id, session_id, language, state, transcript, clients, timings)
        if erased:
            return erased
        answered, just_saved = _preferences_by_voice(founder_id, session_id, language, state, transcript, clients, timings)
        if answered:
            return answered
        from app import agent, prices, providers
        t0 = time.perf_counter()
        agent_client = clients.get("agent")
        voice = None
        if turn:
            injected = agent_client
            request = (lambda payload, on_text: injected(payload)) if injected else (
                clients.get("chain") or providers.Chain().request)

            def agent_client(payload, on_text=None):
                return turn.run(lambda: request(payload, on_text))
            voice = _Voice(turn, session_id, language, clients, timings, started,
                           disclose=not _introduced(state, language) or planner.user_asks_about_ai(transcript, language),
                           prefs=memory.preferences(founder_id))
        # Only real calls prefetch on their own; tests and suites pass their own prefetcher or none.
        prefetcher = clients.get("prefetcher") or (
            prices.default_prefetcher() if turn and not {"agent", "chain", "prices"} & clients.keys() else None)
        if prefetcher:
            items = {row["item"] for row in store.list_entries(founder_id)[-30:] if row.get("item")}
            prefetcher.start(founder_id, "\n".join(
                [f"Recorded items: {', '.join(sorted(items))}" if items else "",
                 *[m["content"] for m in state.get("conversation_history", []) if m.get("role") == "user"], transcript]))
        try:
            reply, next_stage, meta, extra = agent.run(
                founder_id, state, transcript, language, client=agent_client,
                meter=state["_turn_usage"], emit=voice and voice.say, book=clients.get("prices"),
                on_wait=voice and voice.wait_line, just_saved=just_saved, **({"wait": turn.run} if turn else {}),
            )
            if turn:
                turn.check()
        except live.TurnCancelled:
            voice.close()
            # Keep what the caller said, and any tool effect already in state, for the next turn.
            state.pop("_turn_usage", None)
            state.pop("_turn_started_perf", None)
            state["conversation_history"] = [
                *state.get("conversation_history", []), {"role": "user", "content": transcript},
                *([{"role": "assistant", "content": voice.text}] if voice.sentences else [])][-24:]
            store.update_conversation_session(session_id, founder_id, language, "LISTEN", state)
            memory.add_to_call(founder_id, session_id, language, transcript, voice.text)
            raise
        except Exception:
            if voice:
                voice.close()
            raise
        timings["planner"] = round((time.perf_counter() - t0) * 1000)
        timings["agent"] = timings["planner"]
        extra["preferences_changed"] = sorted({*just_saved, *extra.get("preferences_changed", ())})
        pending = extra.pop("facts_pending", None)
        return _finish_reply(session_id, founder_id, language, next_stage, state, reply,
                             clients, timings, use_planner=False, engine_meta=meta,
                             facts_pending=pending, extra=extra, voice=voice)
    if clients.get("brain") == "agent" and not transcript:
        clients = {**clients, "planner_enabled": False}
        if stage == "OPEN":  # Empty call starts need no provider request.
            return _greet(founder_id, session_id, language, state, clients, timings)
        else:
            return _finish_reply(session_id, founder_id, language, stage, state,
                                 TEMPLATES[language]["safe_fallback"][0], clients, timings,
                                 use_planner=False)
    if (clients.get("planner_enabled") or clients.get("turn_engine")) and not (stage == "OPEN" and not transcript):
        from app import turn_engine
        t0 = time.perf_counter()
        reply, next_stage, meta, extra = turn_engine.run_turn(
            founder_id, state, transcript, language, clients, state["_turn_usage"], channel
        )
        timings["planner"] = round((time.perf_counter() - t0) * 1000)
        pending = extra.pop("facts_pending", None)
        extra["turn_debug"] = meta
        return _finish_reply(session_id, founder_id, language, next_stage, state, reply,
                             clients, timings, use_planner=False, engine_meta=meta,
                             facts_pending=pending, extra=extra)
    if stage == "OPEN":
        thread = store.list_open_threads(founder_id)
        thread = next((item for item in thread if item["id"] == state.get("open_thread_id")), None)
        if thread and thread["kind"] == "unpaid_dues":
            act = "thread_dues"
        elif thread:
            act = "thread_action"
        else:
            act = "greeting"
        if not transcript:
            state["awaiting_open_thread"] = bool(thread)
            text_out = _template(act, language, session_id, state)
            timings["total"] = round((time.perf_counter() - started) * 1000)
            return _finish_reply(session_id, founder_id, language, "LISTEN", state, text_out,
                                 clients, timings, response_stage="OPEN",
                                 extra={"transcript": "", "facts_pending": None})
        if thread:
            yn = _yes_no(transcript, language)
            if yn is None:
                act = "thread_dues" if thread["kind"] == "unpaid_dues" else "thread_action"
                return _finish_reply(session_id, founder_id, language, "LISTEN", state,
                                     _template(act, language, session_id, state), clients, timings,
                                     extra={"transcript": transcript})
            if yn:
                if thread["kind"] == "unpaid_dues":
                    store.confirm_open_dues_thread(thread["id"], founder_id, channel=channel)
                else:
                    store.close_open_thread(thread["id"], founder_id)
            state["open_thread_id"] = None
            state["awaiting_open_thread"] = False
            text_out = _template("thread_followup", language, session_id, state)
            timings["total"] = round((time.perf_counter() - started) * 1000)
            return _finish_reply(session_id, founder_id, language, "LISTEN", state, text_out,
                                 clients, timings, extra={"transcript": transcript})
        # _finish_reply inserts the one-time disclosure. Prefixing this template
        # here as well caused the opening and planner to introduce Saakh twice.
        state["reply_basis"] = {}
        stage = "LISTEN"
        transcript_prefix = ""
    else:
        transcript_prefix = ""

    state["reply_basis"] = {}
    if state.get("awaiting_open_thread") and stage == "LISTEN":
        thread_id = state.get("open_thread_id")
        thread = next((item for item in store.list_open_threads(founder_id)
                       if item["id"] == thread_id), None)
        yn = _yes_no(transcript, language)
        if yn is None:
            act = "thread_dues" if thread and thread["kind"] == "unpaid_dues" else "thread_action"
            return _finish_reply(session_id, founder_id, language, "LISTEN", state,
                                 _template(act, language, session_id, state), clients, timings,
                                 extra={"transcript": transcript})
        if yn and thread:
            if thread["kind"] == "unpaid_dues":
                store.confirm_open_dues_thread(thread_id, founder_id, channel=channel)
            else:
                store.close_open_thread(thread_id, founder_id)
        state["open_thread_id"] = None
        state["awaiting_open_thread"] = False
        return _finish_reply(session_id, founder_id, language, "LISTEN", state,
                             _template("thread_followup", language, session_id, state), clients, timings,
                             extra={"transcript": transcript})
    if not transcript:
        text_out = _template("how_today", language, session_id, state)
        timings["total"] = round((time.perf_counter() - started) * 1000)
        return _finish_reply(session_id, founder_id, language, "LISTEN", state, text_out,
                             clients, timings, extra={"transcript": ""})

    # A new business turn may arrive before confirmation. Keep the old
    # extraction pending and process the new turn instead of treating it as a
    # failed yes/no answer. Explicit save still confirms the whole queue.
    carry_pending = None
    carry_transcript = None
    carry_stage = None
    if stage in {"CLARIFY", "CONFIRM"} and _is_decision_request(transcript):
        return _finish_reply(
            session_id, founder_id, language, stage, state,
            _friendly_fallback(language, state.get("pending_facts")), clients, timings,
            facts_pending=state.get("pending_facts"),
            extra={"transcript": transcript, "suspend_pending_context": True},
        )
    if stage == "CLARIFY" and _yes_no(transcript, language) is not None:
        stage = "CONFIRM"
    elif ((stage == "CONFIRM" and _yes_no(transcript, language) is None) or
          (stage == "CLARIFY" and not _is_short_slot_answer(transcript, language))):
        carry_pending = state.get("pending_facts")
        carry_transcript = state.get("pending_transcript")
        carry_stage = stage
        stage = "LISTEN"

    if stage == "LISTEN" and not carry_pending and _is_social_smalltalk(transcript, language):
        return _finish_reply(
            session_id, founder_id, language, "LISTEN", state,
            transcript_prefix + _template("how_today", language, session_id, state),
            clients, timings, extra={"transcript": transcript},
        )

    if stage == "LISTEN":
        t0 = time.perf_counter()
        facts, extraction_usage = extract.extract_with_usage(
            transcript, client=clients.get("extract")
        )
        extract.validate_facts(facts)
        turn_usage = state.get("_turn_usage", {})
        usage_meter.add_token_usage(turn_usage, extraction_usage)
        turn_usage["retries"] = int(turn_usage.get("retries", 0)) + int(
            extraction_usage.get("retries", 0) or 0
        )
        timings["extract"] = round((time.perf_counter() - t0) * 1000)
        LOG.info("Mentor stage=extract founder_id=%s elapsed_ms=%s", founder_id, timings["extract"])
        if not any(facts.get(kind) for kind in ("sold", "spent", "owed_to_me", "dues_paid")):
            if carry_pending:
                return _finish_reply(
                    session_id, founder_id, language, carry_stage, state,
                    _friendly_fallback(language, carry_pending), clients, timings,
                    facts_pending=carry_pending, extra={"transcript": transcript,
                                                        "suspend_pending_context": True},
                )
            state["pending_facts"] = None
            state["pending_transcript"] = None
            reply = _template("empty", language, session_id, state)
            return _finish_reply(session_id, founder_id, language, "LISTEN", state,
                                 transcript_prefix + reply, clients, timings,
                                 extra={"transcript": transcript})
        if carry_pending:
            facts = {kind: [*(carry_pending.get(kind) or []), *(facts.get(kind) or [])]
                     for kind in ("sold", "spent", "owed_to_me", "dues_paid")}
        state["pending_facts"] = facts
        state["pending_transcript"] = "\n".join(
            part for part in (carry_transcript, transcript) if part
        )
        slots = _missing_slots(facts)
        if slots and state["clarify_count"] < CLARIFY_LIMIT:
            state["pending_slot"] = slots[0]
            state["clarify_count"] += 1
            reply = _ask_for_slot(slots[0], language, session_id, state)
            return _finish_reply(session_id, founder_id, language, "CLARIFY", state,
                                 transcript_prefix + reply, clients, timings,
                                 facts_pending=facts, extra={"transcript": transcript})
        outlier = _outlier(facts, store.list_entries(founder_id))
        if outlier:
            state["pending_outlier"] = outlier
            reply = _template("confirm", language, session_id, state)
            return _finish_reply(session_id, founder_id, language, "CONFIRM", state,
                                 transcript_prefix + reply, clients, timings,
                                 facts_pending=facts, extra={"transcript": transcript, "outlier_confirm": True})
        state["pending_slot"] = None
        reply = _template("confirm", language, session_id, state)
        return _finish_reply(session_id, founder_id, language, "CONFIRM", state,
                             transcript_prefix + reply, clients, timings,
                             facts_pending=facts, extra={"transcript": transcript})

    if stage == "CLARIFY":
        clarify_started = time.perf_counter()
        slot = state.get("pending_slot")
        if not _is_short_slot_answer(transcript, language):
            timings["clarify"] = round((time.perf_counter() - clarify_started) * 1000)
            LOG.info("Mentor stage=clarify interrupted_by_current_turn=true founder_id=%s pending_retained=true",
                     founder_id)
            return _finish_reply(
                session_id, founder_id, language, "CLARIFY", state,
                _template("other", language, session_id, state), clients, timings,
                facts_pending=state.get("pending_facts"),
                extra={"transcript": transcript, "suspend_pending_context": True},
            )
        result = fill_one_missing_slot(transcript, slot or {}, filler=slot_filler, language=language)
        timings["clarify"] = round((time.perf_counter() - clarify_started) * 1000)
        LOG.info("Mentor stage=clarify founder_id=%s elapsed_ms=%s", founder_id, timings["clarify"])
        facts = state.get("pending_facts") or {}
        if result and slot:
            facts[slot["kind"]][slot["index"]][slot["field"]] = result["value"]
        else:
            if state["clarify_count"] >= CLARIFY_LIMIT:
                state["pending_facts"] = None
                state["pending_transcript"] = None
                state["pending_slot"] = None
                return _finish_reply(session_id, founder_id, language, "LISTEN", state,
                                     _template("empty", language, session_id, state), clients, timings,
                                     extra={"transcript": transcript})
            state["clarify_count"] += 1
            return _finish_reply(session_id, founder_id, language, "CLARIFY", state,
                                 _template("clarify_again", language, session_id, state), clients, timings,
                                 facts_pending=facts, extra={"transcript": transcript})
        slots = _missing_slots(facts)
        if slots and state["clarify_count"] < CLARIFY_LIMIT:
            state["pending_slot"] = slots[0]
            state["clarify_count"] += 1
            return _finish_reply(session_id, founder_id, language, "CLARIFY", state,
                                 _ask_for_slot(slots[0], language, session_id, state), clients, timings,
                                 facts_pending=facts, extra={"transcript": transcript})
        if slots:
            state["pending_facts"] = None
            state["pending_transcript"] = None
            state["pending_slot"] = None
            return _finish_reply(session_id, founder_id, language, "LISTEN", state,
                                 _template("empty", language, session_id, state), clients, timings,
                                 extra={"transcript": transcript})
        state["pending_facts"] = facts
        state["pending_slot"] = None
        outlier = _outlier(facts, store.list_entries(founder_id))
        if outlier:
            state["pending_outlier"] = outlier
        return _finish_reply(session_id, founder_id, language, "CONFIRM", state,
                             _template("confirm", language, session_id, state), clients, timings,
                             facts_pending=facts, extra={"transcript": transcript,
                                                       "outlier_confirm": bool(outlier)})

    if stage == "CONFIRM":
        yn = _yes_no(transcript, language)
        if yn is None:
            return _finish_reply(session_id, founder_id, language, "CONFIRM", state,
                                 _template("other", language, session_id, state), clients, timings,
                                 facts_pending=state.get("pending_facts"),
                                 extra={"transcript": transcript, "suspend_pending_context": True})
        if not yn:
            state["pending_facts"] = None
            state["pending_transcript"] = None
            state["pending_slot"] = None
            state["pending_outlier"] = None
            return _finish_reply(session_id, founder_id, language, "LISTEN", state,
                                 _template("no_discard", language, session_id, state), clients, timings,
                                 extra={"transcript": transcript, "discarded": True})
        t0 = time.perf_counter()
        facts = state.get("pending_facts") or {}
        saved_turn, count = store.save_turn_with_entries(
            founder_id, channel, state.get("pending_transcript") or "", mode or "text",
            facts, source="self_reported",
        )
        timings["save"] = round((time.perf_counter() - t0) * 1000)
        LOG.info("Mentor stage=save founder_id=%s elapsed_ms=%s entries=%s", founder_id, timings["save"], count)
        t0 = time.perf_counter()
        saved_insight = insight.make_insight(founder_id, saved_turn, language=language)
        timings["insight"] = round((time.perf_counter() - t0) * 1000)
        LOG.info("Mentor stage=insight founder_id=%s elapsed_ms=%s rule=%s", founder_id, timings["insight"], saved_insight["rule"])
        state["pending_facts"] = None
        state["pending_transcript"] = None
        state["pending_outlier"] = None
        state["insight_text"] = saved_insight["text"]
        state["basis"] = saved_insight["basis"]
        state["reply_basis"] = saved_insight["basis"]
        state["turn_id"] = saved_turn
        state["followup_count"] = 0
        turn_entries = [
            {"entry_type": "sold", **fact} for fact in facts.get("sold", [])
        ] + [
            {"entry_type": "spent", **fact} for fact in facts.get("spent", [])
        ] + [
            {"entry_type": "owed_to_me", **fact} for fact in facts.get("owed_to_me", [])
        ] + [
            {"entry_type": "dues_paid", **fact} for fact in facts.get("dues_paid", [])
        ]
        totals = compute.window_totals(turn_entries)
        state["sales_basis"] = {"revenue": totals["revenue"], "units_sold": totals["units_sold"]}
        reply = _saved_ack(facts, language)
        incomplete_rows = compute.window_totals([
            {"entry_type": kind, **fact} for kind in ("sold", "spent", "owed_to_me", "dues_paid")
            for fact in facts.get(kind, [])
        ])["incomplete"]
        return _finish_reply(session_id, founder_id, language, "INSIGHT", state, reply,
                             clients, timings, use_planner=False, extra={"transcript": transcript,
                                                      "saved_entry_count": count,
                                                      "insight": saved_insight,
                                                      "incomplete_count": incomplete_rows})

    # INSIGHT is already spoken with the previous response; the next answer is a follow-up.
    if stage == "INSIGHT":
        stage = "FOLLOW-UP"
    if stage == "FOLLOW-UP":
        state["followup_count"] = state.get("followup_count", 0) + 1
        classifier = intent_classifier or clients.get("intent_classifier")
        classify_started = time.perf_counter()
        intent = classify_intent(transcript, language, classifier=classifier)
        timings["classify"] = round((time.perf_counter() - classify_started) * 1000)
        LOG.info("Mentor stage=classify founder_id=%s elapsed_ms=%s intent=%s",
                 founder_id, timings["classify"], intent["intent"])
        if state.get("awaiting_delta"):
            intent = {"intent": "what_if_price", "delta": _price_delta_in_text(transcript, language)}
            state["awaiting_delta"] = False
        if intent["intent"] == "why":
            state["reply_basis"] = state.get("basis") or {}
            reply = _template("why", language, session_id, state)
        elif intent["intent"] == "what_if_price":
            delta = intent.get("delta")
            sales = state.get("sales_basis") or {}
            units = sales.get("units_sold", 0)
            if delta is None:
                state["awaiting_delta"] = True
                reply = _template("ask_delta", language, session_id, state)
            elif units <= 0:
                state["reply_basis"] = state.get("basis") or {}
                reply = _template("what_if_unknown", language, session_id, state)
            else:
                old_revenue = sales.get("revenue", 0)
                new_revenue = old_revenue + delta * units
                state["reply_basis"] = {"old_revenue": old_revenue, "delta": delta,
                                         "units_sold": units, "new_revenue": new_revenue}
                reply = _template("what_if", language, session_id, state,
                                  delta=insight._format_rupees(delta),
                                  new_revenue=insight._format_rupees(new_revenue))
        elif intent["intent"] == "what_to_do":
            state["reply_basis"] = state.get("basis") or {}
            reply = _template("what_to_do", language, session_id, state)
        elif intent["intent"] == "talk_to_person":
            state["reply_basis"] = {}
            reply = _template("talk", language, session_id, state)
        elif intent["intent"] == "done":
            state["reply_basis"] = {}
            reply = _template("close", language, session_id, state)
            store.create_open_thread(founder_id, "suggested_action",
                                     params={"suggestion": "record_business_day"},
                                     due_on=(_today_india() + timedelta(days=1)).isoformat())
            return _finish_reply(session_id, founder_id, language, "CLOSE", state, reply,
                                 clients, timings, extra={"transcript": transcript})
        else:
            state["reply_basis"] = {}
            reply = _template("other", language, session_id, state)
        if state["followup_count"] >= FOLLOW_UP_LIMIT:
            state["reply_basis"] = {}
            close_reply = _template("close", language, session_id, state)
            store.create_open_thread(founder_id, "suggested_action",
                                     params={"suggestion": "record_business_day"},
                                     due_on=(_today_india() + timedelta(days=1)).isoformat())
            reply += " " + close_reply
            return _finish_reply(session_id, founder_id, language, "CLOSE", state, reply,
                                 clients, timings, extra={"transcript": transcript})
        prompt = _template("followup_prompt", language, session_id, state)
        return _finish_reply(session_id, founder_id, language, "FOLLOW-UP", state,
                             reply + " " + prompt, clients, timings,
                             extra={"transcript": transcript})

    # A valid session should never fall through into a raw exception.
    state = _new_state()
    reply = _template("greeting", language, session_id, state)
    return _finish_reply(session_id, founder_id, language, "LISTEN", state, reply, clients, timings)

