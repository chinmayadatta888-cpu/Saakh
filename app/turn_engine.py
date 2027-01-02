"""Live turn routing, deterministic dispatch and verified reply composition."""

from __future__ import annotations

import json
import logging
import math
import re
from string import Formatter

from app import decision_tools, extract, planner, store, usage, verifier

LOG = logging.getLogger(__name__)
INTENTS = {"record_day", "ask_decision", "answer_slot", "request_draft",
           "confirm_yes", "confirm_no", "undo", "other"}
SLOT_KEYS = {"order_value", "upfront_cost", "cash_on_hand", "expected_inflows",
             "committed_outflows", "customer_pay_days"}
RESULT_NUMBERS = {"cash_gap", "required_advance"}
LANGUAGES = {"en-IN": "English", "ta-IN": "Tamil", "te-IN": "Telugu"}

ROUTER_PROMPT = (
    "Classify only the CURRENT business message. Return exactly JSON with intent, save_requested, slots. "
    "Intent is record_day, ask_decision, answer_slot, request_draft, confirm_yes, confirm_no, undo, or other. "
    "Hypothetical orders and questions about accepting an order are ask_decision, never record_day. "
    "If the user asks a question and also says save, use ask_decision with save_requested true. "
    "Use answer_slot for a reply to a missing scenario field. Do not calculate. "
    "Slots may contain order_value, upfront_cost, cash_on_hand, expected_inflows, committed_outflows, "
    "customer_pay_days. Include only stated fields, using null for unknown. Amounts and days are Latin-digit "
    "JSON numbers. expected_inflows is a list of {amount, within_window} with boolean or null timing. "
    "An inflow that will take time or arrives after costs is outside the window unless explicitly stated otherwise. "
    "committed_outflows is a list of amounts due in the window. Use an empty list only if explicitly none. "
    "Keep earlier scenario fields unless the user corrects them. Never invent values."
)
COMPOSER_PROMPT = (
    "Write a short, natural business reply in the selected language. Return exactly JSON with cited_facts "
    "(list of {fact_id, entities}), allowed_missing_claims (list), decision_stance, spoken_reply. "
    "Use the supplied Python stance and options. Answer the decision first, state the stance and a result. "
    "Use three or four short sentences and at most two numeric placeholders. Every number MUST be a placeholder "
    "such as {cash_gap} or {required_advance}. Never write digits or number words. Use each placeholder "
    "for its named meaning. Never calculate, promise to calculate, or invent facts or names. "
    "Say the cash gap is a gap and the required advance is the advance to request. "
    "For do_not_accept_as_is explicitly say not to accept as-is. Offer options and let the founder decide. "
    "Use everyday spoken language; order, cash, supplier, advance, profit, bill and WhatsApp may be in Latin script. "
    "Never advise on household savings."
)


class TurnError(ValueError):
    pass


def _json_object(raw, keys):
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError):
            raise TurnError("invalid_json") from None
    if not isinstance(raw, dict) or set(raw) != set(keys):
        raise TurnError("invalid_json_shape")
    return raw


def _amount(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and 0 <= value <= 1_000_000_000)


def validate_route(raw):
    obj = _json_object(raw, ("intent", "save_requested", "slots"))
    if obj["intent"] not in INTENTS or not isinstance(obj["save_requested"], bool):
        raise TurnError("invalid_intent")
    slots = obj["slots"]
    if not isinstance(slots, dict) or set(slots) - SLOT_KEYS:
        raise TurnError("invalid_slots")
    for key, value in slots.items():
        if value is None:
            continue
        if key == "expected_inflows":
            if not isinstance(value, list) or len(value) > 20:
                raise TurnError("invalid_inflows")
            for row in value:
                if (not isinstance(row, dict) or set(row) != {"amount", "within_window"} or
                    (row["amount"] is not None and not _amount(row["amount"])) or
                    (row["within_window"] is not None and not isinstance(row["within_window"], bool))):
                    raise TurnError("invalid_inflow")
        elif key == "committed_outflows":
            if _amount(value):
                slots[key] = [value]
                continue
            if not isinstance(value, list) or len(value) > 20 or not all(_amount(x) for x in value):
                raise TurnError("invalid_outflows")
        elif not _amount(value) or (key == "customer_pay_days" and
                                    (not isinstance(value, int) or value > 3650)):
            raise TurnError(f"invalid_slot:{key}")
    return obj


def _complete(client, system, payload, meter):
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
    if hasattr(client, "structured"):
        response = client.structured(messages=messages)
    else:
        response = client.complete(messages=messages, tools=None, tool_choice="none",
                                   response_format={"type": "json_object"})
    content = planner._field(planner._response_message(response), "content")
    usage.add_token_usage(meter, usage.response_token_usage(response, messages, content or ""))
    return content


def _decision_cue(text):
    value = text.casefold()
    return any(cue in value for cue in (
        "should i accept", "should i take", "should we accept", "accept this order",
        "take the order", "advice first", "give me the advice", "తీసుకోవచ్చా", "తీసుకోవాలా",
        "అంగీకరించాలా", "తీసుకోవడం మంచిదా", "సలహా", "ஏற்கலாமா", "எடுக்கலாமா",
        "ஒப்புக்கொள்ளலாமா", "ஆலோசனை",
    ))


def _hypothetical(text):
    return any(cue in text.casefold() for cue in (
        "what if", "if i ", "if we ", "should i ", "should we ", "would i ",
        "అనుకుంటే", "తీసుకుంటే", "ఉంటే", "చేయాలా", "என்றால்", "செய்தால்", "எடுத்தால்",
    ))


# "after 30 days", "in two weeks", "next month", "30 రోజుల తర్వాత", "30 நாட்களுக்குப் பிறகு".
_DELAYED = re.compile(
    r"\b(?:after|in|within)\s+(?:\w+\s+){1,2}(?:days?|weeks?|months?)\b|\b(?:days?|weeks?|months?)\s+(?:later|after)\b"
    r"|\bnext\s+(?:week|month)\b"
    r"|(?:రోజుల|రోజులు|రోజు|వారాల|వారం|నెలల|నెల)\s*(?:తర్వాత|తరువాత|తరవాత)|వచ్చే\s+(?:వారం|నెల)"
    r"|(?:நாட்களுக்கு|நாளைக்கு|நாட்கள்|நாள்|வாரத்துக்கு|வாரத்திற்கு|வாரம்|மாதத்துக்கு|மாதத்திற்கு|மாதம்)ப?்?\s*(?:பிறகு|பின்|அப்புறம்|கழித்து)"
    r"|அடுத்த\s+(?:வாரம்|மாதம்)", re.IGNORECASE)
_IMMEDIATE = r"(?:today|now|advance|upfront|immediately|ఇప్పుడు|ఈరోజు|ఈ రోజు|ఇవాళ|అడ్వాన్స్|இப்போது|இப்போ|இன்று|முன்பணம்)"


def _paid_at_once(amount, text):
    """True when the words right beside this amount say it is paid now."""
    number = re.escape(f"{float(amount):g}" if float(amount) < 1e6 else str(int(float(amount))))
    after, before = r"[^\d.,?!]{0,20}", r"[^\d.,?!]{0,4}"
    return bool(re.search(rf"(?<!\d){number}(?!\d){after}{_IMMEDIATE}|{_IMMEDIATE}{before}(?<!\d){number}(?!\d)",
                          text, re.IGNORECASE))


def _conservative_timing(slots, text):
    """A clearly delayed inflow cannot fund the upfront window."""
    plain = re.sub(r"(?<=\d),(?=\d)", "", text)
    if slots.get("expected_inflows") and _DELAYED.search(plain):
        slots = {**slots, "expected_inflows": [
            row if not isinstance(row, dict) or not isinstance(row.get("amount"), (int, float))
            or _paid_at_once(row["amount"], plain) else {**row, "within_window": False}
            for row in slots["expected_inflows"]]}
    late = ("take time", "takes time", "will take time", "arrive later", "comes later",
            "రావడానికి సమయం", "సమయం పడుతుంది", "ఆలస్యంగా", "நேரம் ஆகும்", "தாமதமாக")
    rows = slots.get("expected_inflows")
    if rows and any(cue in text.casefold() for cue in late):
        slots = dict(slots)
        # With multiple amounts, exclude unqualified inflows conservatively.
        slots["expected_inflows"] = [{**row, "within_window": False} for row in rows]
    return slots


def _merge_slots(old, new):
    merged = dict(old or {})
    for key, value in new.items():
        if value is None:
            continue
        if key == "expected_inflows" and merged.get(key) and value:
            rows = [dict(row) for row in merged[key]]
            for row in value:
                match = next((r for r in rows if r["amount"] == row["amount"]), None)
                if match is not None:
                    if row["within_window"] is not None:
                        match["within_window"] = row["within_window"]
                else:
                    rows.append(dict(row))
            merged[key] = rows
        else:
            merged[key] = value
    return merged


_PROMISES = ("i will calculate", "i'll calculate", "let me calculate", "i will check",
             "i'll check", "let's look at the gap", "let us calculate",
             "లెక్కిస్తాను", "లెక్కించి చెబుతాను", "లెక్క వేస్తాను", "చూసి చెబుతాను",
             "கணக்கிடுகிறேன்", "கணக்கிட்டு சொல்கிறேன்", "பார்த்துச் சொல்கிறேன்")
_STANCE_CUES = {
    "do_not_accept_as_is": ("do not accept", "don't accept", "avoid accepting", "not accept as-is",
                            "అలాగే తీసుకోవద్దు", "అలాగే అంగీకరించవద్దు", "ఇప్పుడే తీసుకోవద్దు",
                            "ఇలాగే ఆర్డర్ తీసుకోవద్దు", "అలాగే ఆర్డర్ తీసుకోవద్దు",
                            "அப்படியே ஏற்க வேண்டாம்", "அப்படியே எடுக்க வேண்டாம்"),
    "accept": ("can accept", "accept the order", "తీసుకోవచ్చు", "ஏற்கலாம்", "எடுக்கலாம்"),
    "accept_with_conditions": ("with conditions", "if the terms", "నిబంధన", "షరతు", "நிபந்தனை"),
}
_ROLE_CUES = {
    "cash_gap": ("gap", "shortfall", "లోటు", "కొరత", "பற்றாக்குறை", "இடைவெளி"),
    "required_advance": ("advance", "అడ్వాన్స్", "ముందస్తు", "முன்பணம்"),
}


def _format_number(value):
    # Indian grouping, with decimal precision retained when needed.
    whole, _, fraction = format(value, ".2f").partition(".")
    tail, head = whole[-3:], whole[:-3]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*groups, tail]) + (("." + fraction.rstrip("0")) if fraction.rstrip("0") else "")


def verify_composition(raw, result, language, entities=()):
    packet = _json_object(raw, ("cited_facts", "allowed_missing_claims", "decision_stance", "spoken_reply"))
    if packet["decision_stance"] != result["stance"]:
        raise TurnError("stance_mismatch")
    if not isinstance(packet["cited_facts"], list) or not isinstance(packet["allowed_missing_claims"], list):
        raise TurnError("invalid_citations")
    for fact in packet["cited_facts"]:
        if (not isinstance(fact, dict) or set(fact) != {"fact_id", "entities"} or
            fact["fact_id"] not in result or not isinstance(fact["entities"], list)):
            raise TurnError("unknown_citation")
        for entity in fact["entities"]:
            if not isinstance(entity, str) or not any(entity.casefold() == e.casefold() for e in entities):
                raise TurnError("unknown_entity")
    if packet["allowed_missing_claims"]:
        raise TurnError("unsupported_missing_claim")
    text = packet["spoken_reply"]
    if not isinstance(text, str) or not text.strip() or len(text) > 1200:
        raise TurnError("invalid_reply")
    numbers = verifier.check_template_numbers(text, RESULT_NUMBERS.intersection(result))
    if not numbers.passed:
        raise TurnError(numbers.violations[0])
    fields = numbers.checked
    literal = "".join(part for part, _, _, _ in Formatter().parse(text))
    folded = text.casefold()
    if any(p in folded for p in _PROMISES):
        raise TurnError("promise_without_result")
    if not fields or not any("{" + f + "}" in text for f in RESULT_NUMBERS):
        raise TurnError("missing_result_placeholder")
    if not any(cue in folded for cue in _STANCE_CUES.get(result["stance"], ())):
        raise TurnError("missing_stance")
    # Match each placeholder to the closest semantic label in its sentence.
    for field in fields:
        for match in re.finditer(r"\{" + field + r"\}", text):
            clause = re.split(r"[.!?।\n]", text[:match.start()])[-1] + text[match.start():]
            clause = re.split(r"[.!?।\n]", clause)[0].casefold()
            pos = clause.find("{" + field + "}")
            labels = re.sub(r"\{[^{}]+\}", lambda m: " " * len(m.group()), clause)
            cues = [(abs(m.start() - pos), key) for key, terms in _ROLE_CUES.items()
                    for term in terms for m in re.finditer(re.escape(term), labels)]
            if not cues or min(cues)[1] != field:
                raise TurnError("placeholder_role_mismatch")
    if any(term in folded for terms in planner._HOUSEHOLD_TERMS.values() for term in terms):
        raise TurnError("household_savings")
    if not planner._language_is_clean_with_terms(literal, language):
        raise TurnError("language_mismatch")
    absence = verifier.check_false_absence(literal, [], True)
    polarity = verifier.check_polarity(literal, {"polarity_signals": result.get("polarity_signals", [])})
    if not absence.passed:
        raise TurnError("false_absence")
    if not polarity.passed:
        raise TurnError("polarity_mismatch")
    rendered = text.replace("₹{", "{").format(
        **{key: "₹" + _format_number(result[key]) for key in RESULT_NUMBERS}
    )
    return packet, rendered


_TEXT = {
    "en-IN": {
        "retry": "I couldn't verify that request. Please say it again.",
        "pending": "Save these details?",
        "recorded": "I've noted the business details.",
        "saved": "Saved your business details.",
        "discarded": "I discarded the pending details.",
        "draft_confirm": "The WhatsApp draft is ready to review. Should I mark it ready?",
        "draft_ready": "The WhatsApp draft is ready. Sending is simulated.",
        "draft_discard": "I discarded the draft.",
        "undo": "The last saved turn was undone.",
        "undo_empty": "There is no eligible saved turn to undo.",
        "other": "Tell me the business decision or record you want to discuss.",
        "gap": "Do not accept as-is. The cash gap is ₹{cash_gap} before payment. You could ask for an advance of ₹{required_advance}, split the delivery, or decline.",
        "loss": "Do not accept as-is. The order value is below the upfront cost. You could renegotiate or decline.",
        "accept": "You can consider accepting on the stated cash timing. Confirm the payment terms before deciding.",
        "fields": {"order_value": "What is the order value?", "upfront_cost": "What must you pay upfront?",
                   "cash_on_hand": "How much business cash is available now?",
                   "expected_inflows": "What money is expected before the upfront costs are due?",
                   "committed_outflows": "How much is already committed before the customer pays?",
                   "amount": "How much is that expected payment?",
                   "within_window": "Will that payment arrive before the upfront costs are due?"},
    },
    "ta-IN": {
        "retry": "இந்த விவரத்தைச் சரிபார்க்க முடியவில்லை. மீண்டும் சொல்லுங்கள்.",
        "pending": "இந்த விவரங்களைச் சேமிக்கலாமா?",
        "recorded": "வணிக விவரங்களைக் குறித்துக்கொண்டேன்.",
        "saved": "உங்கள் வணிக விவரங்களைச் சேமித்தேன்.",
        "discarded": "சேமிக்காத விவரங்களை நீக்கினேன்.",
        "draft_confirm": "WhatsApp வரைவு தயாராக உள்ளது. இதைத் தயாராகக் குறிக்கலாமா?",
        "draft_ready": "WhatsApp வரைவு தயாராக உள்ளது. அனுப்புவது simulation மட்டுமே.",
        "draft_discard": "வரைவை நீக்கினேன்.",
        "undo": "கடைசிப் பதிவைத் திரும்பப் பெற்றேன்.",
        "undo_empty": "திரும்பப் பெறக்கூடிய பதிவு இல்லை.",
        "other": "வணிகத்தில் எந்த முடிவு அல்லது பதிவைப் பற்றிப் பேச விரும்புகிறீர்கள்?",
        "gap": "இப்போதைய நிலையில் ஏற்க வேண்டாம். பணம் வரும்முன் ₹{cash_gap} பற்றாக்குறை உள்ளது. ₹{required_advance} முன்பணம் கேட்கலாம், அல்லது விநியோகத்தைப் பிரிக்கலாம்.",
        "loss": "இப்போதைய நிலையில் ஏற்க வேண்டாம். முன்செலவு ஆர்டர் மதிப்பைவிட அதிகம். மீண்டும் பேசி விலையை மாற்றலாம் அல்லது மறுக்கலாம்.",
        "accept": "சொன்ன பண நேரத்தின்படி ஏற்கலாம் என்று பரிசீலிக்கலாம். முடிவுக்கு முன் கட்டண நிபந்தனைகளை உறுதிசெய்யுங்கள்.",
        "fields": {"order_value": "ஆர்டரின் மதிப்பு என்ன?", "upfront_cost": "முன்கூட்டியே எவ்வளவு செலுத்த வேண்டும்?",
                   "cash_on_hand": "இப்போது வணிகத்துக்குக் கையில் எவ்வளவு பணம் உள்ளது?",
                   "expected_inflows": "முன்செலவுக்கு முன் என்ன பணம் வர எதிர்பார்க்கிறீர்கள்?",
                   "committed_outflows": "வாடிக்கையாளர் பணம் தரும்முன் ஏற்கெனவே எவ்வளவு செலுத்த வேண்டும்?",
                   "amount": "அந்தப் பணம் எவ்வளவு?", "within_window": "அந்தப் பணம் முன்செலவுக்கு முன் வருமா?"},
    },
    "te-IN": {
        "retry": "ఈ వివరాన్ని నిర్ధారించలేకపోయాను. మళ్లీ చెప్పండి.",
        "pending": "ఈ వివరాలు సేవ్ చేయాలా?",
        "recorded": "వ్యాపార వివరాలు గుర్తుపెట్టుకున్నాను.",
        "saved": "మీ వ్యాపార వివరాలు సేవ్ చేశాను.",
        "discarded": "సేవ్ చేయని వివరాలను తొలగించాను.",
        "draft_confirm": "WhatsApp ముసాయిదా సిద్ధంగా ఉంది. దీన్ని సిద్ధంగా గుర్తించాలా?",
        "draft_ready": "WhatsApp ముసాయిదా సిద్ధంగా ఉంది. పంపడం అనుకరణ మాత్రమే.",
        "draft_discard": "ముసాయిదాను తొలగించాను.",
        "undo": "చివరి నమోదును వెనక్కి తీసుకున్నాను.",
        "undo_empty": "వెనక్కి తీసుకోగల నమోదు లేదు.",
        "other": "ఏ వ్యాపార నిర్ణయం లేదా నమోదు గురించి మాట్లాడాలో చెప్పండి.",
        "gap": "ఇలాగే ఆర్డర్ తీసుకోవద్దు. చెల్లింపు రాకముందు ₹{cash_gap} నగదు లోటు ఉంది. ₹{required_advance} అడ్వాన్స్ అడగవచ్చు లేదా డెలివరీని విడగొట్టవచ్చు.",
        "loss": "ఇలాగే ఆర్డర్ తీసుకోవద్దు. ముందుగా చెల్లించే ఖర్చు ఆర్డర్ విలువ కంటే ఎక్కువ. ధర గురించి మళ్లీ మాట్లాడవచ్చు లేదా వద్దనుకోవచ్చు.",
        "accept": "చెప్పిన చెల్లింపు సమయాల ప్రకారం ఆర్డర్ తీసుకోవచ్చు. నిర్ణయానికి ముందు చెల్లింపు నిబంధనలు చూసుకోండి.",
        "fields": {"order_value": "ఆర్డర్ విలువ ఎంత?", "upfront_cost": "ముందుగా ఎంత చెల్లించాలి?",
                   "cash_on_hand": "ఇప్పుడు వ్యాపారానికి చేతిలో ఎంత నగదు ఉంది?",
                   "expected_inflows": "ముందు ఖర్చులు చెల్లించేలోపు ఏ డబ్బు వస్తుందని ఆశిస్తున్నారు?",
                   "committed_outflows": "కస్టమర్ చెల్లించేలోపు ఇప్పటికే ఎంత చెల్లించాలి?",
                   "amount": "ఆ చెల్లింపు ఎంత?", "within_window": "ఆ డబ్బు ముందస్తు ఖర్చుల కంటే ముందు వస్తుందా?"},
    },
}


def render_decision(result, language):
    lines = _TEXT[language]
    if result["status"] == "insufficient_data":
        field = result["missing_fields"][0].split(".")[-1]
        return lines["fields"][field]
    if result["cash_gap"] > 0:
        return lines["gap"].format(**{key: _format_number(result[key]) for key in RESULT_NUMBERS})
    if result["stance"] == "accept_with_conditions":
        return {
            "en-IN": "Consider accepting only with agreed payment terms. Confirm the timing and margin first.",
            "ta-IN": "கட்டண நிபந்தனைகளை உறுதிசெய்த பிறகு ஏற்கலாம். நேரத்தையும் லாபத்தையும் முதலில் பாருங்கள்.",
            "te-IN": "చెల్లింపు నిబంధనలు ఒప్పుకున్నాకే తీసుకోవచ్చు. ముందుగా సమయం, లాభం సరిచూసుకోండి.",
        }[language]
    return lines["accept"] if result["stance"] == "accept" else lines["loss"]


def compose(result, language, client, meter):
    feedback = None
    for attempt in range(2):
        payload = {"tool_result": result, "selected_language": LANGUAGES[language],
                   "register": "everyday spoken business language", "verification_feedback": feedback}
        try:
            raw = _complete(client, COMPOSER_PROMPT, payload, meter)
            packet, text = verify_composition(raw, result, language)
            return text, "composer" if not attempt else "retry", "verified", packet, feedback
        except TurnError as exc:
            feedback = str(exc)
            LOG.warning("Composer rejected attempt=%s rule=%s", attempt + 1, feedback.partition(":")[0])
        except Exception as exc:
            feedback = type(exc).__name__
            LOG.warning("Composer unavailable reason=%s", feedback)
            break
    return render_decision(result, language), "fallback", "fallback", None, feedback


def run_turn(founder_id, state, text, language, clients, meter, channel="browser"):
    """Return reply, stage, metadata and extras. No pending entry is written implicitly."""
    lines = _TEXT[language]
    scenario = state.setdefault("scenario_state", {})
    client = clients.get("turn_engine") or clients.get("planner")
    meta = {"intent": "other", "slots": dict(scenario), "tools_called": [],
            "verifier_result": "verified", "path": "deterministic"}
    extra = {"transcript": text, "facts_pending": state.get("pending_facts")}
    stage = "LISTEN"
    if not text:
        return lines["other"], stage, meta, extra
    try:
        client = client or planner.SarvamPlannerClient()
        route = validate_route(_complete(client, ROUTER_PROMPT, {
            "current_message": text, "scenario_state": scenario,
            "pending_save": bool(state.get("pending_facts")),
            "draft_pending": bool(state.get("draft_pending")),
            "selected_language": language,
        }, meter))
    except Exception as exc:
        LOG.warning("Router rejected reason=%s", str(exc).partition(":")[0] if isinstance(exc, TurnError) else type(exc).__name__)
        meta.update(path="fallback", verifier_result="fallback", reason="router_failed")
        return lines["retry"], stage, meta, extra
    intent = route["intent"]
    route["slots"] = _conservative_timing(route["slots"], text)
    if (intent in {"ask_decision", "answer_slot"} and scenario.get("expected_inflows")
            and not route["slots"].get("expected_inflows")):
        previous = {"expected_inflows": scenario["expected_inflows"]}
        revised = _conservative_timing(previous, text)
        if revised != previous:
            route["slots"] = {**route["slots"], **revised}
    if _decision_cue(text) or (intent == "record_day" and _hypothetical(text)):
        intent = "ask_decision"
    exact_yes = text.strip().casefold().strip(" .!?") in {
        "yes", "yeah", "correct", "confirm", "save", "save it", "save these details",
        "అవును", "సరే", "సేవ్ చేయండి", "ఈ వివరాలు సేవ్ చేయి", "ஆம்", "சரி",
        "இந்த விவரங்களைச் சேமி",
    }
    exact_no = text.strip().casefold().strip(" .!?") in {
        "no", "nope", "discard", "కాదు", "వద్దు", "இல்லை", "இல்ல",
    }
    if exact_yes:
        intent = "confirm_yes"
    elif exact_no:
        intent = "confirm_no"
    # A router cannot introduce a numeric value absent from this turn or the scenario.
    known = set(planner._numbers_in_text(text))
    def collect(value):
        if isinstance(value, dict):
            for v in value.values():
                collect(v)
        elif isinstance(value, list):
            for v in value:
                collect(v)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            known.add(format(value, "g"))
    collect(scenario)
    def grounded(value):
        if isinstance(value, dict):
            return all(grounded(v) for v in value.values())
        if isinstance(value, list):
            return all(grounded(v) for v in value)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            from decimal import Decimal
            return any(Decimal(str(value)) == Decimal(n) for n in known)
        return True
    if not grounded(route["slots"]):
        meta.update(intent=intent, path="fallback", verifier_result="fallback", reason="ungrounded_slot")
        return lines["retry"], stage, meta, extra
    meta["intent"] = intent
    prefix = ""
    pending = state.get("pending_facts")
    folded = text.casefold()
    negative_save = any(cue in folded for cue in ("don't save", "do not save", "save చేయవద్దు",
                                                   "சேமிக்க வேண்டாம்", "సేవ్ చేయవద్దు"))
    save_cue = any(cue in folded for cue in ("save it", "save this", "save these", "save the details",
                                             "confirm these", "సేవ్ చేయ", "భద్రపరచండి",
                                             "சேமிக்க", "சேமி", "பதிவு செய்"))
    should_save = not negative_save and (
        (save_cue and (route["save_requested"] or intent == "ask_decision")) or
        (exact_yes and not state.get("draft_pending"))
    )
    if should_save and pending:
        _, count = store.save_turn_with_entries(founder_id, channel, state.get("pending_transcript") or "",
                                                "text", pending, source="self_reported")
        state["pending_facts"] = state["pending_transcript"] = None
        state["pending_reminded"] = False
        extra["saved_entry_count"] = count
        prefix = lines["saved"] + " "
    if intent == "confirm_no":
        if state.get("draft_pending"):
            state["draft_pending"] = None
            reply = lines["draft_discard"]
        else:
            state["pending_facts"] = state["pending_transcript"] = None
            state["pending_reminded"] = False
            reply = lines["discarded"]
    elif intent == "confirm_yes":
        if state.get("draft_pending"):
            draft = state.pop("draft_pending")
            extra["whatsapp_draft"] = draft["message"]
            reply = lines["draft_ready"]
        else:
            reply = "" if prefix else lines["other"]
    elif intent == "undo":
        undone = store.undo_last_confirmed_turn(founder_id)
        reply = lines["undo"] if undone else lines["undo_empty"]
        extra["undo_result"] = undone
    elif intent == "record_day":
        try:
            facts, used = extract.extract_with_usage(text, client=clients.get("extract"))
            extract.validate_facts(facts)
            usage.add_token_usage(meter, used)
            if any(facts.values()):
                pending = state.get("pending_facts") or {}
                state["pending_facts"] = {k: [*(pending.get(k) or []), *(facts.get(k) or [])]
                                         for k in ("sold", "spent", "owed_to_me", "dues_paid")}
                state["pending_transcript"] = "\n".join(filter(None, [state.get("pending_transcript"), text]))
                state["pending_reminded"] = False
                stage = "CONFIRM"
                reply = lines["recorded"]
            else:
                reply = lines["retry"]
        except (ValueError, KeyError, TypeError):
            reply = lines["retry"]
            meta.update(path="fallback", verifier_result="fallback", reason="extraction_failed")
    elif intent in {"ask_decision", "answer_slot", "request_draft"}:
        scenario = _merge_slots(scenario, route["slots"])
        state["scenario_state"] = scenario
        meta["slots"] = dict(scenario)
        result = decision_tools.cashflow_timeline(scenario)
        meta["tools_called"].append("cashflow_timeline")
        meta["tool_results"] = {"cashflow_timeline": result}
        state["last_cashflow_result"] = result
        if result["status"] == "insufficient_data":
            reply = render_decision(result, language)
        elif intent == "request_draft":
            if result["required_advance"] <= 0:
                reply = render_decision(result, language)
            else:
                draft = decision_tools.draft_message(recipient="customer", advance_amount=result["required_advance"],
                                                     language=language)
                state["draft_pending"] = draft
                extra["draft_preview"] = draft["message"]
                meta["tools_called"].append("draft_message")
                meta["tool_results"]["draft_message"] = draft
                reply = lines["draft_confirm"]
        else:
            reply, path, status, packet, reason = compose(result, language, client, meter)
            meta.update(path=path, verifier_result=status, reason=reason)
            if packet:
                extra["advice_packet"] = packet
    else:
        reply = lines["other"]
    reply = (prefix + reply).strip()
    if state.get("pending_facts") and not state.get("pending_reminded"):
        reply += " " + lines["pending"]
        state["pending_reminded"] = True
    extra["facts_pending"] = state.get("pending_facts")
    extra["turn_debug"] = meta
    return reply, stage, meta, extra
