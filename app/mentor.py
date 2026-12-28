"""Short, deterministic mentor conversations; models can only fill or classify JSON."""

import hashlib
import json
import logging
import re
import time
from datetime import date, timedelta
from math import isfinite

from app import compute, extract, insight, planner, rewriter, store, stt, tts
from app.i18n import get_language

LOG = logging.getLogger(__name__)
INTENTS = {"why", "what_if_price", "what_to_do", "done", "talk_to_person", "other"}
FOLLOW_UP_LIMIT = 3
CLARIFY_LIMIT = 2

# These are approved whole replies. Each act has three choices in each language.
TEMPLATES = {
    "ta-IN": {
        "greeting": [
            "வணக்கம், நான் சாக், ஒரு செயற்கை நுண்ணறிவு உதவியாளர். இன்று உங்கள் வணிகம் எப்படி இருந்தது?",
            "வணக்கம். நான் சாக், செயற்கை நுண்ணறிவு. இன்று வணிகத்தில் என்ன நடந்தது?",
            "வணக்கம், நான் சாக் என்ற செயற்கை நுண்ணறிவு. உங்கள் வணிக நாள் எப்படி சென்றது?",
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
        "insight_prompt": ["இதைக் குறித்து ஏன் என்று கேட்கலாம் அல்லது விலையை மாற்றிப் பார்த்து கணக்கிடலாம். முடிவு உங்களுடையது.", "இந்தக் கணக்கை விளக்கச் சொல்லலாம் அல்லது வேறு விலையை முயன்று பார்க்கலாம். நீங்கள் முடிவு செய்யுங்கள்.", "ஏன் என்று கேட்கலாம்; விலையை மாற்றினால் என்ன ஆகும் என்றும் பார்க்கலாம். தேர்வு உங்களுடையது."],
        "insight": ["பதிவுகள் காட்டுவது இதுதான்: {detail}", "நீங்கள் உறுதிப்படுத்திய பதிவுகளிலிருந்து: {detail}", "உங்கள் வணிகப் பதிவுகள் சொல்வது: {detail}"],
        "followup_prompt": ["இதற்கான காரணம், விலை மாற்றக் கணக்கு, அடுத்த செயல், அல்லது முடிவு என்று சொல்லலாம்.", "ஏன் என்று கேளுங்கள், விலை மாற்றத்தைப் பாருங்கள், அடுத்த செயலைக் கேளுங்கள், அல்லது முடிக்கலாம்.", "காரணம், விலை மாற்றம், அடுத்த செயல், முடிவு, அல்லது மனித உதவி என்று தேர்வு செய்யுங்கள்."],
        "why": ["இந்த விளக்கம் பதிவிட்ட விற்பனை மற்றும் செலவுகளை ஒப்பிட்டது. தேவையெனில் பதிவுகளைப் பார்க்கலாம்.", "நான் சேமித்த வணிகப் பதிவுகளை ஒப்பிட்டே இதைச் சொன்னேன். முடிவு உங்களுடையது.", "இந்தக் கருத்து பதிவுகளில் உள்ள விற்பனை மற்றும் செலவு விவரங்களிலிருந்து வந்தது."],
        "ask_delta": ["ஒவ்வொன்றின் விலையை எவ்வளவு மாற்றிப் பார்க்க விரும்புகிறீர்கள்?", "ஒரு பொருளுக்கு எவ்வளவு விலை மாற்றம் என்று சொல்லுங்கள்.", "விற்கும் ஒவ்வொன்றின் விலையில் எவ்வளவு மாற்றம் என்று கூறுங்கள்."],
        "what_if": ["ஒரு அலகின் விலையை {delta} மாற்றி, அதே அளவு விற்றதாகக் கொண்டால், வருவாய் {new_revenue} ஆகும். வாடிக்கையாளர் தேவை மாறுமா என்பதை இது கணக்கிடாது.", "ஒரு விற்பனை அலகுக்கு {delta} மாற்றம் செய்து, விற்பனை அளவு மாறவில்லை என்றால், கணக்கிட்ட வருவாய் {new_revenue}. தேவை எப்படி மாறும் என்று இது கூறாது.", "விற்பனை அளவு அதேபடி இருக்கும் என்ற கருதுகோளில், ஒவ்வொன்றின் விலையில் {delta} மாற்றம் செய்தால் வருவாய் {new_revenue}. இது தேவையைப் பற்றிய கணிப்பு அல்ல."],
        "what_if_unknown": ["இந்த விற்பனைக்கு பதிவு செய்த அளவு இல்லை. அதனால் இந்தக் கணக்கைச் செய்ய முடியவில்லை.", "எத்தனை விற்றது என்ற பதிவு இல்லை. அளவைச் சொன்னால் கணக்கிடலாம்.", "இந்த விற்பனை அளவு தெரியாததால் விலை மாற்றக் கணக்கைச் சொல்ல முடியாது."],
        "what_to_do": ["நாளை விற்பனை, செலவைப் பதிவு செய்யலாம் அல்லது வாங்கும் விலையைச் சரிபார்க்கலாம். இரண்டுக்கும் உங்கள் நேரம் தேவை; அதன் மதிப்பை நான் கணிக்க முடியாது. முடிவு உங்களுடையது.", "ஒரு தேர்வு: நாளைய விற்பனையைப் பதிவு செய்யுங்கள். மற்றொரு தேர்வு: வாங்கும் விலையைப் பாருங்கள். இரண்டுக்கும் நேரம் தேவை; செலவை நான் ஊகிக்க மாட்டேன்.", "நீங்கள் விரும்பினால் பதிவைத் தொடரலாம் அல்லது வாங்கும் விலையைப் பார்க்கலாம். இவற்றுக்கு நேரம் தேவை; அதன் மதிப்பை நான் ஊகிக்க மாட்டேன். தேர்வு உங்களுடையது."],
        "other": ["நான் வணிகப் பதிவுகளைப் புரியவைத்து, விலை மாற்றக் கணக்கைக் காட்ட முடியும். வேறு விஷயத்திற்கு மனிதரிடம் பேசுங்கள்.", "நான் விற்பனை, செலவு, வரவேண்டிய தொகை, விலை மாற்றக் கணக்கு ஆகியவற்றில் உதவுகிறேன். வேறு உதவிக்கு மனிதரிடம் பேசுங்கள்.", "வணிகப் பதிவுகள் அல்லது விலை மாற்றம் பற்றி கேட்கலாம். வேறு விஷயத்திற்கு மனித உதவி தேவைப்படும்."],
        "talk": ["மனித உதவி இன்னும் இணைக்கப்படவில்லை. தயவுசெய்து உங்கள் உள்ளூர் ஆதரவு நபரைத் தொடர்புகொள்ளுங்கள்.", "இங்கு நேரடி மனிதர் இல்லை. நம்பகமான உள்ளூர் உதவியாளரை அணுகுங்கள்.", "மனிதருடன் பேசும் வசதி இன்னும் இல்லை. உங்கள் வழக்கமான ஆதரவு நபரிடம் பேசுங்கள்."],
        "close": ["நாளைக்கு ஒரு எளிய செயல்: வணிக நாள் முடிந்ததும் விற்பனையைப் பதிவு செய்யுங்கள். நேரம் தேவை; முடிவு உங்களுடையது.", "நாளை விற்பனை அல்லது செலவைப் பதிவு செய்யலாம். நேரத்தின் மதிப்பை நான் கணிக்க மாட்டேன்; செய்வதா வேண்டாமா என்பது உங்கள் முடிவு.", "நாளைக்கு ஒரு தேர்வு: வணிகப் பதிவைத் தொடருங்கள். நேரம் தேவைப்படும்; முடிவு உங்களுடையது."],
        "safe_fallback": ["இந்த வணிகப் பதிவைப் புரியச் சொல்ல முடியவில்லை. மீண்டும் முயற்சிக்கவும்.", "இந்த விவரத்தை விளக்க முடியவில்லை. மீண்டும் சொல்லுங்கள்.", "வணிக விவரம் தெளிவாகவில்லை. மறுபடியும் முயற்சிக்கவும்."],
    },
    "te-IN": {
        "greeting": ["నమస్కారం, నేను సాఖ్, ఒక కృత్రిమ మేధస్సు సహాయకుడిని. ఈరోజు మీ వ్యాపారం ఎలా సాగింది?", "హలో. నేను సాఖ్, కృత్రిమ మేధస్సు. ఈరోజు వ్యాపారంలో ఏమైంది?", "నమస్కారం. నేను సాఖ్ అనే కృత్రిమ మేధస్సును. మీ వ్యాపార రోజు ఎలా ఉంది?"],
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
        "insight_prompt": ["దీనికి కారణం అడగండి లేదా ధర మారితే ఎలా ఉంటుందో చూడండి. నిర్ణయం మీదే.", "ఈ లెక్కను వివరించమని అడగండి లేదా మరో ధరతో లెక్కించండి. మీరు నిర్ణయించండి.", "ఎందుకు అని అడగవచ్చు; ధర మారితే ఏమవుతుందో చూడవచ్చు. ఎంపిక మీదే."],
        "insight": ["నమోదులు ఇలా చూపిస్తున్నాయి: {detail}", "మీరు నిర్ధారించిన నమోదుల ప్రకారం: {detail}", "మీ వ్యాపార నమోదులు చెప్పేది: {detail}"],
        "followup_prompt": ["కారణం, ధర మార్పు లెక్క, తదుపరి పని, లేదా ముగింపు అని చెప్పండి.", "ఎందుకు అని అడగండి, ధర మార్పు చూడండి, తదుపరి పని అడగండి, లేదా ముగించండి.", "కారణం, ధర మార్పు, తదుపరి పని, ముగింపు, లేదా మనిషితో మాట్లాడటం ఎంచుకోండి."],
        "why": ["ఈ వివరణ నమోదు చేసిన అమ్మకాలు, ఖర్చులను పోల్చింది. కావాలంటే ఆ నమోదులను చూడండి.", "భద్రపరిచిన వ్యాపార నమోదులను పోల్చి ఈ మాట చెప్పాను. నిర్ణయం మీదే.", "ఈ సూచన నమోదు చేసిన అమ్మకాలు, ఖర్చుల వివరాలపై ఆధారపడింది."],
        "ask_delta": ["ఒక్కో వస్తువు ధరను ఎంత మార్చి చూడాలనుకుంటున్నారు?", "ఒక్కో వస్తువుకు ఎంత ధర మార్పు అని చెప్పండి.", "అమ్మే ఒక్కో వస్తువు ధరలో ఎంత మార్పు చేయాలి?"],
        "what_if": ["ఒక్కో యూనిట్ ధరను {delta} మార్చి, అమ్మిన పరిమాణం అలాగే ఉంటే, లెక్కించిన ఆదాయం {new_revenue}. డిమాండ్ మారుతుందో ఇది చెప్పదు.", "అమ్మిన పరిమాణం మారలేదని అనుకుంటే, ఒక్కో అమ్మకపు యూనిట్ ధరలో {delta} మార్పుతో ఆదాయం {new_revenue}. ఇది డిమాండ్ అంచనా కాదు.", "అదే సంఖ్యలో అమ్మారని అనుకుంటే, ఒక్కో వస్తువు ధరను {delta} మార్చినప్పుడు ఆదాయం {new_revenue}. కస్టమర్ల డిమాండ్ గురించి ఇది చెప్పదు."],
        "what_if_unknown": ["ఈ అమ్మకానికి పరిమాణం నమోదు కాలేదు. అందుకే ఈ లెక్క చేయలేను.", "ఎన్ని అమ్మారో నమోదు లేదు. పరిమాణం చెబితే లెక్కిస్తాను.", "అమ్మిన పరిమాణం తెలియక ధర మార్పు లెక్క చెప్పలేను."],
        "what_to_do": ["రేపు అమ్మకాలు, ఖర్చులు నమోదు చేయవచ్చు లేదా కొనుగోలు ధర చూడవచ్చు. రెండింటికీ మీ సమయం అవసరం; దాని విలువను నేను అంచనా వేయలేను. నిర్ణయం మీదే.", "ఒక ఎంపిక: రేపటి అమ్మకాలు నమోదు చేయండి. మరో ఎంపిక: కొనుగోలు ధర చూడండి. రెండింటికీ సమయం పడుతుంది; ఖర్చును నేను ఊహించను.", "మీకు నచ్చితే నమోదులు కొనసాగించండి లేదా కొనుగోలు ధరను చూడండి. సమయం పడుతుంది; దాని విలువను నేను ఊహించను. ఎంపిక మీదే."],
        "other": ["వ్యాపార నమోదులను వివరించగలను, ధర మార్పు లెక్క చూపగలను. వేరే విషయం కోసం మనిషితో మాట్లాడండి.", "అమ్మకాలు, ఖర్చులు, రావాల్సిన బాకీ, ధర మార్పు లెక్కలో సహాయం చేస్తాను. ఇతర సహాయం కోసం మనిషిని సంప్రదించండి.", "వ్యాపార నమోదులు లేదా ధర మార్పు గురించి అడగండి. వేరే విషయానికి మనిషి సహాయం అవసరం."],
        "talk": ["ప్రత్యక్ష మానవ సహాయం ఇంకా అందుబాటులో లేదు. మీ స్థానిక సహాయకుడిని సంప్రదించండి.", "ఇక్కడ మనిషి సహాయకుడు లేరు. మీకు తెలిసిన స్థానిక సహాయకుడితో మాట్లాడండి.", "మనిషితో మాట్లాడే సదుపాయం ఇంకా కలపలేదు. మీ సాధారణ సహాయకుడిని సంప్రదించండి."],
        "close": ["రేపటి కోసం ఒక సులభమైన పని: వ్యాపారం ముగిసినప్పుడు అమ్మకాలను నమోదు చేయండి. సమయం పడుతుంది; నిర్ణయం మీదే.", "రేపు అమ్మకాలు లేదా ఖర్చులు నమోదు చేయవచ్చు. సమయం విలువను నేను అంచనా వేయను; చేయాలా వద్దా మీరే నిర్ణయించండి.", "రేపటి ఎంపిక: వ్యాపార నమోదును కొనసాగించండి. సమయం పడుతుంది; నిర్ణయం మీదే."],
        "safe_fallback": ["ఈ వ్యాపార నమోదును వివరించలేకపోయాను. మళ్లీ ప్రయత్నించండి.", "ఈ వివరాన్ని చెప్పలేకపోయాను. మళ్లీ చెప్పండి.", "వ్యాపార వివరాలు స్పష్టంగా లేవు. మరోసారి ప్రయత్నించండి."],
    },
    "en-IN": {
        "greeting": ["Hello, I am Saakh, an AI assistant. How was your business today?", "Hello. I am Saakh, an artificial intelligence assistant. What happened in your business today?", "I am Saakh, an AI assistant. How did the business day go?"],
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
        "insight_prompt": ["You can ask why, or try a price change calculation. The choice is yours.", "Ask me to explain this, or try a different price in a calculation. You decide.", "You can ask why or see a price change calculation. It is your choice."],
        "insight": ["Here is what the records show: {detail}", "From the entries you confirmed: {detail}", "Your business records show this: {detail}"],
        "followup_prompt": ["You can ask why, try a price change, ask what to do, or say done.", "Ask why, try a price change calculation, ask for an action, or finish.", "Choose why, a price change, a next action, done, or talk to a person."],
        "why": ["This explanation compares the recorded sales and expenses. You can review those entries.", "I compared the business entries you recorded. The decision is yours.", "This reflection comes from the recorded sales and expenses."],
        "ask_delta": ["How much would you like to change the price per item?", "Tell me the price change per item to try.", "By how much should we change the selling price of each item?"],
        "what_if": ["If the price changes by {delta} per unit and the same number is sold, calculated revenue is {new_revenue}. This does not predict demand.", "Assuming the same number of units sold, a {delta} change per unit gives revenue of {new_revenue}. This is not a demand forecast.", "With the recorded sales quantity unchanged, a {delta} price change per unit gives revenue of {new_revenue}. Customer demand may change; this calculation does not estimate it."],
        "what_if_unknown": ["There is no recorded quantity for this sale, so I cannot calculate this.", "I do not have the number of units sold. Tell me the quantity and I can calculate it.", "The recorded sales quantity is missing, so I cannot show a price change calculation."],
        "what_to_do": ["Tomorrow you could record sales and expenses or check a purchase price. Both take your time; I cannot price that time. The choice is yours.", "One option is to record tomorrow's sales. Another is to check a purchase price. Both take time; I will not guess their cost.", "You could continue the records or review a purchase price. Both take time, which I cannot estimate. You decide."],
        "other": ["I can explain business records and calculate a price change. Please ask a person about other matters.", "I can help with sales, expenses, unpaid amounts, and price change calculations. For other help, talk to a person.", "Ask me about business records or a price change. Other matters need help from a person."],
        "talk": ["Live human support is not connected yet. Please contact your local support person.", "There is no live person here yet. Please speak with someone you trust locally.", "A person is not connected through this page. Please contact your usual support person."],
        "close": ["One simple thing for tomorrow: record sales after the business day. It takes time; the choice is yours.", "Tomorrow you could record sales or expenses. I cannot price the time it takes; you decide whether to do it.", "One option for tomorrow is to continue the business record. It takes time; the choice is yours."],
        "safe_fallback": ["I could not explain this business record. Please try again.", "I could not explain that detail. Please say it again.", "That business detail is unclear. Please try once more."],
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
        return TEMPLATES[language]["safe_fallback"][0]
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
    if value in yes[language]:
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


def _speak(text, language, clients, timings):
    started = time.perf_counter()
    speech = tts.synthesize(text, language_code=language, client=clients.get("tts"))
    timings["tts"] = round((time.perf_counter() - started) * 1000)
    LOG.info("Mentor stage=tts language=%s elapsed_ms=%s", language, timings["tts"])
    return speech


def _finish_reply(session_id, founder_id, language, stage, state, text, clients, timings,
                  *, response_stage=None, facts_pending=None, extra=None):
    state["turn_index"] = state.get("turn_index", 0) + 1
    session_timings = dict(state.get("timings_ms", {}))
    for key, value in timings.items():
        if key != "total":
            session_timings[key] = session_timings.get(key, 0) + value
    state["timings_ms"] = session_timings
    store.update_conversation_session(session_id, founder_id, language, stage, state)
    speech = _speak(text, language, clients, timings)
    session_timings["tts"] = session_timings.get("tts", 0) + timings.get("tts", 0)
    session_timings["total"] = round(sum(value for key, value in session_timings.items() if key != "total"))
    state["timings_ms"] = session_timings
    store.update_conversation_session(session_id, founder_id, language, stage, state)
    response_stage = response_stage or stage
    return _response(session_id, response_stage, text, language, session_timings,
                     audio=speech.get("audio_b64", ""), facts_pending=facts_pending,
                     chips=_chips(response_stage, language, facts_pending, state),
                     extra={**(extra or {}), "estimated_cost_inr": speech.get("estimated_cost_inr", 0)})


def _chips(stage, language, facts_pending, state):
    choices = {
        "en-IN": {"yes": "Yes", "no": "No", "why": "Why", "what_if": "What if I raise the price", "what_to_do": "What should I do", "done": "Done", "talk": "Talk to a person"},
        "ta-IN": {"yes": "ஆம்", "no": "இல்லை", "why": "ஏன்?", "what_if": "விலையை உயர்த்தினால்?", "what_to_do": "என்ன செய்யலாம்?", "done": "முடிந்தது", "talk": "ஒருவரிடம் பேசவும்"},
        "te-IN": {"yes": "అవును", "no": "కాదు", "why": "ఎందుకు?", "what_if": "ధర పెంచితే?", "what_to_do": "ఏం చేయాలి?", "done": "ముగించు", "talk": "మనిషితో మాట్లాడండి"},
    }[language]
    if state.get("open_thread_id"):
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
            "pending_facts": None, "pending_transcript": None, "pending_slot": None,
            "open_thread_id": None, "awaiting_delta": False, "reply_basis": {}}


def converse(founder, *, session_id=None, language=None, text=None, audio_path=None,
             channel="browser", mode=None, clients=None, slot_filler=None,
             intent_classifier=None):
    """Advance one session step. No record is written until the founder confirms."""
    clients = clients or {}
    founder_id = founder["id"]
    language = language or founder.get("language") or "ta-IN"
    get_language(language)
    timings = {}
    started = time.perf_counter()
    transcript = text.strip() if isinstance(text, str) else ""
    if audio_path is not None:
        t0 = time.perf_counter()
        result = stt.transcribe_file(audio_path, mode=mode or get_language(language).default_stt_mode,
                                     language_code=language, client=clients.get("stt"), return_metadata=True)
        transcript = (result.get("transcript") if isinstance(result, dict) else result) or ""
        timings["stt"] = round((time.perf_counter() - t0) * 1000)
        LOG.info("Mentor stage=stt language=%s elapsed_ms=%s", language, timings["stt"])
        if not transcript.strip():
            raise stt.TranscriptionError("No speech was detected.")
        transcript = transcript.strip()

    session = store.get_conversation_session(session_id, founder_id) if session_id else None
    if session is None or session["stage"] == "CLOSE":
        state = _new_state()
        state["open_thread_id"] = ( _opening_thread(founder_id) or {}).get("id")
        session_id = store.create_conversation_session(founder_id, language, "OPEN", state)
        session = {"id": session_id, "stage": "OPEN", "state": state}
    else:
        state = session["state"]
        if session["language"] != language:
            # Every reply and every continuation follows the newly selected language.
            session["language"] = language

    stage = session["stage"]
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
        # Preserve the first-contact AI disclosure even when a caller begins by speaking.
        opening = _template(act, language, session_id, state)
        state["reply_basis"] = {}
        stage = "LISTEN"
        transcript_prefix = opening + " "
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

    if stage == "LISTEN":
        t0 = time.perf_counter()
        facts = extract.extract(transcript, client=clients.get("extract"))
        extract.validate_facts(facts)
        timings["extract"] = round((time.perf_counter() - t0) * 1000)
        LOG.info("Mentor stage=extract founder_id=%s elapsed_ms=%s", founder_id, timings["extract"])
        state["pending_facts"] = facts
        state["pending_transcript"] = transcript
        slots = _missing_slots(facts)
        if not any(facts.get(kind) for kind in ("sold", "spent", "owed_to_me", "dues_paid")):
            state["pending_facts"] = None
            state["pending_transcript"] = None
            reply = _template("empty", language, session_id, state)
            return _finish_reply(session_id, founder_id, language, "LISTEN", state,
                                 transcript_prefix + reply, clients, timings,
                                 extra={"transcript": transcript})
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
                                 _template("confirm", language, session_id, state), clients, timings,
                                 facts_pending=state.get("pending_facts"), extra={"transcript": transcript})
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
        original_request = state.get("pending_transcript") or transcript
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
        reflection = _template("insight", language, session_id, state, detail=saved_insight["text"])
        ask = _template("insight_prompt", language, session_id, state)
        reply = reflection if saved_insight["rule"] == "insufficient_data" else reflection + " " + ask
        planner_result = None
        rewrite_result = None
        final_packet = None
        presented_tool_results = {}
        whatsapp_draft = None
        final_verifier_status = "fallback"
        if clients.get("planner") is not None or clients.get("planner_enabled"):
            planner_started = time.perf_counter()
            planner_result = planner.plan_advice(
                founder_id,
                language="en-IN",
                user_request=original_request,
                offline_context={"rule": saved_insight["rule"], "basis": saved_insight["basis"]},
                offline_reply=reply,
                client=clients.get("planner"),
            )
            timings["planner"] = max(
                planner_result.get("latency_ms", 0),
                round((time.perf_counter() - planner_started) * 1000),
            )
            state["planner_status"] = planner_result["verifier_status"]
            LOG.info("Mentor stage=planner founder_id=%s verifier_status=%s elapsed_ms=%s",
                     founder_id, planner_result["verifier_status"], timings["planner"])
            if planner_result["verifier_status"] == "verified":
                rewrite_result = rewriter.rewrite_packet(
                    planner_result["packet"], language=language,
                    tool_results=planner_result["tool_results"], founder_id=founder_id,
                    offline_reply=reply, client=clients.get("rewriter"),
                )
                timings["rewrite"] = rewrite_result["latency_ms"]
                reply = rewrite_result["spoken_reply"]
                whatsapp_draft = rewrite_result["whatsapp_draft"]
                if rewrite_result["rewrite_status"] != "fallback":
                    final_packet = dict(planner_result["packet"])
                    final_packet["spoken_reply"] = reply
                    final_verifier_status = "verified"
                presented_tool_results = dict(planner_result["tool_results"])
                if "draft_message" in presented_tool_results:
                    if whatsapp_draft is None:
                        presented_tool_results.pop("draft_message")
                    else:
                        draft = dict(presented_tool_results["draft_message"])
                        draft["message"] = whatsapp_draft
                        presented_tool_results["draft_message"] = draft
            else:
                rewrite_status = "skipped_en" if language == "en-IN" else "fallback"
                reply = rewriter.ensure_ai_disclosure(reply, language)
                rewrite_result = {
                    "rewrite_status": rewrite_status, "latency_ms": 0,
                    "spoken_reply": reply, "whatsapp_draft": None,
                    "verifier_checks": [], "retries": 0,
                }
        else:
            rewrite_status = "skipped_en" if language == "en-IN" else "fallback"
            reply = rewriter.ensure_ai_disclosure(reply, language)
            rewrite_result = {
                "rewrite_status": rewrite_status, "latency_ms": 0,
                "spoken_reply": reply, "whatsapp_draft": None,
                "verifier_checks": [], "retries": 0,
            }
        timings["rewrite"] = rewrite_result["latency_ms"]
        state["rewrite_status"] = rewrite_result["rewrite_status"]
        state["verifier_status"] = final_verifier_status
        LOG.info("Mentor stage=verifier founder_id=%s verifier_status=%s",
                 founder_id, final_verifier_status)
        LOG.info("Mentor stage=rewrite founder_id=%s rewrite_status=%s elapsed_ms=%s",
                 founder_id, rewrite_result["rewrite_status"], rewrite_result["latency_ms"])
        incomplete_rows = compute.window_totals([
            {"entry_type": kind, **fact} for kind in ("sold", "spent", "owed_to_me", "dues_paid")
            for fact in facts.get(kind, [])
        ])["incomplete"]
        return _finish_reply(session_id, founder_id, language, "INSIGHT", state, reply,
                             clients, timings, extra={"transcript": transcript,
                                                      "saved_entry_count": count,
                                                      "insight": saved_insight,
                                                      "incomplete_count": incomplete_rows,
                                                      "rewrite_status": rewrite_result["rewrite_status"],
                                                      "rewrite_latency_ms": rewrite_result["latency_ms"],
                                                      "verifier_status": final_verifier_status,
                                                      "rewrite_verifier_checks": rewrite_result["verifier_checks"],
                                                      "whatsapp_draft": whatsapp_draft,
                                                      "advice_packet": final_packet,
                                                      **({
                                                          "verifier_status": planner_result["verifier_status"],
                                                          "verifier_checks": planner_result["verifier_checks"],
                                                          "planner_tool_results": presented_tool_results,
                                                      } if planner_result else {})})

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

