"""Every word on the cards and in their messages, in the three languages. No numbers are written here."""

MONTHS = {
    "en-IN": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    "te-IN": "జనవరి ఫిబ్రవరి మార్చి ఏప్రిల్ మే జూన్ జులై ఆగస్టు సెప్టెంబర్ అక్టోబర్ నవంబర్ డిసెంబర్".split(),
    "ta-IN": "ஜனவரி பிப்ரவரி மார்ச் ஏப்ரல் மே ஜூன் ஜூலை ஆகஸ்ட் செப்டம்பர் அக்டோபர் நவம்பர் டிசம்பர்".split(),
}

TEXT = {
    "en-IN": {
        "title_sales": {"today": "Today's sales", "yesterday": "Yesterday's sales", "this_week": "This week's sales",
                        "last_week": "Last week's sales", "this_month": "This month's sales", "last_month": "Last month's sales"},
        "title_top_products": "Top products", "title_dues": "Money owed to you",
        "title_month_comparison": "This month and last month", "title_business": "Business card",
        "total_sales": "Total sales", "days_recorded": "Days with sales saved", "daily_average": "Average on those days",
        "by_item": "By item", "by_day": "Day by day", "top_items": "Top items", "quantity": "Quantity", "amount": "Amount",
        "item": "Item", "date": "Date", "customer": "Customer",
        "this_month_so_far": "This month so far", "last_month_same_days": "Last month, same days", "last_month_full": "Whole of last month",
        "up": "{percent}% more than the same days last month", "down": "{percent}% less than the same days last month",
        "same": "Same as the same days last month",
        "total_owed": "Still to come", "days_late": "{n} days late", "day_late": "1 day late", "not_late": "Not late yet", "as_of": "As of {date}",
        "no_sales": "No sales are saved for {dates}.", "no_dues": "No money owed to you is saved, as of {date}.",
        "no_price": "Sales saved without a price, not counted here: {n}", "unnamed": "No name",
        "private": "Private", "public": "Public", "sample": "Sample data",
        "private_note": "Anyone who has this link can open it until {date}. Share it only with people you trust.",
        "scan": "Scan to open on a phone", "local_only": "A phone cannot open this link or QR now. Saakh is accepting only this computer.",
        "from_records": "Counted from the sales saved with Saakh", "ai": "Saakh is an AI assistant. Prototype, DEMO ONLY.",
        "sell": "What we sell", "area": "Area", "ask_price": "Ask for price",
        "draft_note": "Only you can see this. It becomes public after you approve it in the phone.",
        "nothing_yet": "Nothing to show yet. Add your name and what you sell in the phone.",
        "expired": "This card has expired. Ask Saakh to send a new one.",
        "sms": "Saakh: {title}, {dates}. Open: {link}", "sms_draft": "Saakh: Your business card is ready to check. It is not public yet. Open: {link}",
        "sms_business": "Saakh: Your public business card. Open: {link}",
        "sent": "Sent to your phone.", "which_days": "Which days should I send: today, yesterday or this month?",
        "which_card": "What should I send: sales, top products or money owed to you?",
        "too_many": "I have sent many cards in the last hour. Please open those first.",
    },
    "te-IN": {
        "title_sales": {"today": "ఈరోజు అమ్మకాలు", "yesterday": "నిన్నటి అమ్మకాలు", "this_week": "ఈ వారం అమ్మకాలు",
                        "last_week": "పోయిన వారం అమ్మకాలు", "this_month": "ఈ నెల అమ్మకాలు", "last_month": "పోయిన నెల అమ్మకాలు"},
        "title_top_products": "ఎక్కువ అమ్ముడైనవి", "title_dues": "మీకు రావాల్సిన డబ్బు",
        "title_month_comparison": "ఈ నెల, పోయిన నెల", "title_business": "బిజినెస్ కార్డ్",
        "total_sales": "మొత్తం అమ్మకాలు", "days_recorded": "అమ్మకాలు నమోదైన రోజులు", "daily_average": "ఆ రోజుల్లో సగటు",
        "by_item": "ఏది ఎంత", "by_day": "రోజువారీగా", "top_items": "ఎక్కువ అమ్ముడైనవి", "quantity": "ఎన్ని", "amount": "మొత్తం",
        "item": "వస్తువు", "date": "తేదీ", "customer": "కస్టమర్",
        "this_month_so_far": "ఈ నెల ఇప్పటివరకు", "last_month_same_days": "పోయిన నెల, అవే రోజులు", "last_month_full": "పోయిన నెల మొత్తం",
        "up": "పోయిన నెల అవే రోజుల కంటే {percent}% ఎక్కువ", "down": "పోయిన నెల అవే రోజుల కంటే {percent}% తక్కువ",
        "same": "పోయిన నెల అవే రోజులతో సమానం",
        "total_owed": "ఇంకా రావాల్సింది", "days_late": "{n} రోజులు ఆలస్యం", "day_late": "1 రోజు ఆలస్యం", "not_late": "ఇంకా ఆలస్యం కాలేదు", "as_of": "{date} నాటికి",
        "no_sales": "{dates}: అమ్మకాలు ఏవీ నమోదు కాలేదు.", "no_dues": "{date} నాటికి మీకు రావాల్సిన డబ్బు ఏదీ నమోదు కాలేదు.",
        "no_price": "ధర లేకుండా నమోదైనవి, ఇక్కడ కలపలేదు: {n}", "unnamed": "పేరు లేదు",
        "private": "ప్రైవేట్", "public": "పబ్లిక్", "sample": "నమూనా డేటా (Sample data)",
        "private_note": "ఈ లింక్ ఉన్న ఎవరైనా {date} వరకు దీన్ని తెరవగలరు. నమ్మకమైన వాళ్ళకే పంపండి.",
        "scan": "ఫోన్‌లో తెరవడానికి స్కాన్ చేయండి", "local_only": "ఈ లింక్, QR ఇప్పుడు ఫోన్‌లో తెరుచుకోవు. సాఖ్ ప్రస్తుతం ఈ కంప్యూటర్‌కి మాత్రమే అందుబాటులో ఉంది.",
        "from_records": "సాఖ్‌లో నమోదైన అమ్మకాల నుంచి లెక్కించినవి", "ai": "సాఖ్ ఒక AI అసిస్టెంట్. ప్రోటోటైప్, DEMO ONLY.",
        "sell": "మేము అమ్మేవి", "area": "ఏరియా", "ask_price": "ధర అడగండి",
        "draft_note": "ఇది మీకు మాత్రమే కనిపిస్తుంది. ఫోన్‌లో మీరు ఓకే చేశాకే పబ్లిక్ అవుతుంది.",
        "nothing_yet": "చూపించడానికి ఇంకా ఏమీ లేదు. మీ పేరు, మీరు అమ్మేవి ఫోన్‌లో చేర్చండి.",
        "expired": "ఈ కార్డ్ గడువు ముగిసింది. కొత్తది పంపమని సాఖ్‌ని అడగండి.",
        "sms": "సాఖ్: {title}, {dates}. తెరవండి: {link}", "sms_draft": "సాఖ్: మీ బిజినెస్ కార్డ్ సిద్ధంగా ఉంది, ఒకసారి చూడండి. ఇంకా పబ్లిక్ కాలేదు. తెరవండి: {link}",
        "sms_business": "సాఖ్: మీ పబ్లిక్ బిజినెస్ కార్డ్. తెరవండి: {link}",
        "sent": "మీ ఫోన్‌కి పంపాను.", "which_days": "ఏ రోజుల అమ్మకాలు పంపాలి: ఈరోజువా, నిన్నటివా, ఈ నెలవా?",
        "which_card": "ఏది పంపాలి: అమ్మకాలా, ఎక్కువ అమ్ముడైనవా, రావాల్సిన డబ్బా?",
        "too_many": "ఈ గంటలో చాలా కార్డులు పంపాను. ముందు అవి చూడండి.",
    },
    "ta-IN": {
        "title_sales": {"today": "இன்றைய விற்பனை", "yesterday": "நேற்றைய விற்பனை", "this_week": "இந்த வார விற்பனை",
                        "last_week": "போன வார விற்பனை", "this_month": "இந்த மாத விற்பனை", "last_month": "போன மாத விற்பனை"},
        "title_top_products": "அதிகம் விற்றவை", "title_dues": "உங்களுக்கு வர வேண்டிய பணம்",
        "title_month_comparison": "இந்த மாதம், போன மாதம்", "title_business": "பிசினஸ் கார்டு",
        "total_sales": "மொத்த விற்பனை", "days_recorded": "விற்பனை பதிவான நாட்கள்", "daily_average": "அந்த நாட்களின் சராசரி",
        "by_item": "எது எவ்வளவு", "by_day": "நாள் வாரியாக", "top_items": "அதிகம் விற்றவை", "quantity": "எத்தனை", "amount": "தொகை",
        "item": "பொருள்", "date": "தேதி", "customer": "வாடிக்கையாளர்",
        "this_month_so_far": "இந்த மாதம் இதுவரை", "last_month_same_days": "போன மாதம், அதே நாட்கள்", "last_month_full": "போன மாதம் முழுவதும்",
        "up": "போன மாதம் அதே நாட்களை விட {percent}% அதிகம்", "down": "போன மாதம் அதே நாட்களை விட {percent}% குறைவு",
        "same": "போன மாதம் அதே நாட்களுக்குச் சமம்",
        "total_owed": "இன்னும் வர வேண்டியது", "days_late": "{n} நாள் தாமதம்", "day_late": "1 நாள் தாமதம்", "not_late": "இன்னும் தாமதம் இல்லை", "as_of": "{date} நிலவரப்படி",
        "no_sales": "{dates}: விற்பனை எதுவும் பதிவாகவில்லை.", "no_dues": "{date} நிலவரப்படி, வர வேண்டிய பணம் எதுவும் பதிவாகவில்லை.",
        "no_price": "விலை இல்லாமல் பதிவானவை, இங்கே சேர்க்கவில்லை: {n}", "unnamed": "பெயர் இல்லை",
        "private": "தனிப்பட்டது", "public": "பொது", "sample": "மாதிரித் தரவு (Sample data)",
        "private_note": "இந்த லிங்க் உள்ள எவரும் {date} வரை இதைத் திறக்கலாம். நம்பிக்கையானவர்களுக்கு மட்டும் அனுப்புங்கள்.",
        "scan": "போனில் திறக்க ஸ்கேன் செய்யுங்கள்", "local_only": "இந்த லிங்க்கும் QR-ம் இப்போது போனில் திறக்காது. சாக் இப்போது இந்தக் கணினிக்கு மட்டுமே கிடைக்கிறது.",
        "from_records": "சாக்கில் பதிவான விற்பனையிலிருந்து கணக்கிட்டது", "ai": "சாக் ஒரு AI உதவியாளர். முன்மாதிரி, DEMO ONLY.",
        "sell": "நாங்கள் விற்பவை", "area": "பகுதி", "ask_price": "விலை கேளுங்கள்",
        "draft_note": "இது உங்களுக்கு மட்டுமே தெரியும். போனில் நீங்கள் சம்மதித்த பிறகே பொதுவாகும்.",
        "nothing_yet": "காட்ட இன்னும் எதுவும் இல்லை. உங்கள் பெயரையும் நீங்கள் விற்பவற்றையும் போனில் சேருங்கள்.",
        "expired": "இந்தக் கார்டின் காலம் முடிந்துவிட்டது. புதியதை அனுப்ப சாக்கிடம் கேளுங்கள்.",
        "sms": "சாக்: {title}, {dates}. திறக்க: {link}", "sms_draft": "சாக்: உங்கள் பிசினஸ் கார்டு தயார், ஒருமுறை பாருங்கள். இன்னும் பொதுவாகவில்லை. திறக்க: {link}",
        "sms_business": "சாக்: உங்கள் பொது பிசினஸ் கார்டு. திறக்க: {link}",
        "sent": "உங்க போனுக்கு அனுப்பிட்டேன்.", "which_days": "எந்த நாள் விற்பனை அனுப்பணும்: இன்னைக்கா, நேத்தா, இந்த மாசமா?",
        "which_card": "எதை அனுப்பணும்: விற்பனையா, அதிகம் வித்ததா, வர வேண்டிய பணமா?",
        "too_many": "இந்த ஒரு மணி நேரத்துல நிறைய கார்டு அனுப்பிட்டேன். முதல்ல அதைப் பாருங்க.",
    },
}


def day(value, language):
    return f"{value.day} {MONTHS[language][value.month - 1]} {value.year}"


def dates(start, end, language):
    if start is None or start == end:
        return day(end, language)
    months = MONTHS[language]
    if (start.year, start.month) == (end.year, end.month):
        return f"{start.day}–{day(end, language)}"
    year = f" {start.year}" if start.year != end.year else ""
    return f"{start.day} {months[start.month - 1]}{year} – {day(end, language)}"


def count(value):
    """A number with Indian grouping and at most two decimals: 1,23,456.5"""
    value = round(float(value), 2)
    whole, _, rest = f"{abs(value):.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    rest = rest.rstrip("0")
    return ("-" if value < 0 else "") + ",".join([*groups, tail]) + (f".{rest}" if rest else "")


def rupees(value):
    return "₹" + count(value)
