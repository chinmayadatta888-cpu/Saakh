"""Single-model tool planner with strict local AdvicePacket verification."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

from app import decision_tools, store, usage as usage_meter, verifier

LOG = logging.getLogger(__name__)
MODEL = "sarvam-105b-conversations"
MAX_TOOL_CALLS = 3
HISTORY_MESSAGE_LIMIT = 10
MAX_COMPLETION_TOKENS = 384


@dataclass(frozen=True)
class CitedFact:
    fact_id: str
    entities: list[str]


@dataclass(frozen=True)
class AdvicePacket:
    cited_facts: list[CitedFact]
    allowed_missing_claims: list[str]
    decision_stance: Literal["warn", "caution", "neutral", "insufficient_data"]
    spoken_reply: str


class PlannerError(ValueError):
    pass


def cash_gap_reply(simulation, language):
    """Render only a Python-computed gap when the model reply cannot be used."""
    if not isinstance(simulation, dict) or simulation.get("status") not in {"ok", "incomplete"}:
        return None
    gap = simulation.get("cash_gap")
    if not isinstance(gap, (int, float)) or gap <= 0:
        return None
    amount = f"₹{gap:,.0f}" if float(gap).is_integer() else f"₹{gap:,.2f}"
    return {
        "en-IN": f"There's a known cash gap of {amount} before payment. You could ask the customer for an advance.",
        "ta-IN": f"பணம் வருவதற்கு முன் {amount} பணப் பற்றாக்குறை உள்ளது. வாடிக்கையாளரிடம் முன்பணம் கேட்கலாம்.",
        "te-IN": f"చెల్లింపు రాకముందు {amount} నగదు లోటు ఉంది. కస్టమర్‌ను ముందస్తు చెల్లింపు అడగవచ్చు.",
    }[language]


class SarvamPlannerClient:
    """Thin SDK wrapper; the API key is read from the loaded environment only."""

    def __init__(self, client=None):
        if client is not None:
            self.client = client
            return
        api_key = os.environ.get("SARVAM_API_KEY")
        if not api_key:
            raise PlannerError("planner_not_configured")
        from sarvamai import SarvamAI
        self.client = SarvamAI(api_subscription_key=api_key)

    def complete(self, *, messages, tools=None, tool_choice="auto", response_format=None):
        return self.client.chat.completions_v2(
            model=MODEL,
            messages=messages,
            tools=tools,
            tool_choice=tool_choice,
            response_format=response_format,
            parallel_tool_calls=False,
            max_tokens=MAX_COMPLETION_TOKENS,
        )

    def structured(self, *, messages):
        """Strict-JSON routing/composition without tool calls or reasoning tokens."""
        return self.client.chat.completions_v2(
            model=MODEL, messages=messages, reasoning_effort="none",
            response_format={"type": "json_object"}, max_tokens=512,
        )


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "compute_product_margin",
            "description": "Calculate product margin using a stored actual unit cost. Never estimate a missing cost.",
            "parameters": {"type": "object", "properties": {
                "product": {"type": "string"}, "unit": {"type": "string"},
                "selling_price": {"type": "number"},
            }, "required": ["product", "unit", "selling_price"], "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "simulate_decision",
            "description": "Calculate the known cash gap for a proposed business credit order. Inputs must be stated by the user; do not calculate or fill gaps.",
            "parameters": {"type": "object", "properties": {
                "order_cost": {"type": "number"},
                "customer_payment_amount": {"type": "number"},
                "customer_payment_days": {"type": "integer"},
                "supplier_due_days": {"type": "integer"},
            }, "required": ["order_cost", "customer_payment_amount", "customer_payment_days", "supplier_due_days"],
                "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_message",
            "description": "Build a fixed polite WhatsApp business advance request. Call only after simulate_decision reports a positive cash gap. The deterministic tool supplies the gap amount.",
            "parameters": {"type": "object", "properties": {
                "recipient": {"type": "string"},
            }, "required": ["recipient"], "additionalProperties": False},
        },
    },
]

_ADVICE_JSON = {
    "type": "json_object",
}
_NUMBER_RE = verifier._DIGIT_NUMBER
_SECRET_TEXT_RE = re.compile(
    r"(?i)(sk_[a-z0-9_]{10,}|(?:api_subscription_key|api[_-]?key|authorization|bearer)\s*[:=]?\s*[^\s,;]+)"
)
_DISCLOSURE = {
    "en-IN": ("i am saakh, an ai assistant", "i'm saakh, an ai assistant", "i’m saakh, an ai assistant", "saakh is an ai assistant", "i'm saakh, your ai business partner", "i am saakh, your ai business partner", "your ai business partner"),
    "ta-IN": ("நான் சாக், ஒரு செயற்கை நுண்ணறிவு உதவியாளர்", "நான் சாக், செயற்கை நுண்ணறிவு", "நான் சாக் என்ற செயற்கை நுண்ணறிவு"),
    "te-IN": ("నేను సాఖ్, ఒక కృత్రిమ మేధస్సు సహాయకుడిని", "నేను సాఖ్, కృత్రిమ మేధస్సు", "సాఖ్ ఒక కృత్రిమ మేధస్సు సహాయకుడు"),
}
_HOUSEHOLD_TERMS = {
    "en-IN": ("household savings", "family savings", "personal savings", "save at home", "household budget"),
    "ta-IN": ("குடும்ப சேமிப்பு", "வீட்டு சேமிப்பு", "குடும்ப பணம்"),
    "te-IN": ("కుటుంబ పొదుపు", "ఇంటి పొదుపు", "కుటుంబ డబ్బు"),
}
_BUSINESS_LOANWORDS = frozenset({
    "order", "cash", "advance", "profit", "milk", "tea", "sales", "sale",
    "customer", "supplier", "price", "payment", "credit", "cost", "rent",
    "bill", "stock", "margin", "business", "wedding", "hall", "gap", "cups",
    "meals", "meal", "oil", "loan", "amount", "due", "money", "balance", "income",
    "busy", "cashflow", "function", "credit", "liters", "litres", "customer",
    "business", "order", "supplier", "advance", "gap", "profit", "loss",
})


def _field(value, name, default=None):
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _response_message(response):
    choices = _field(response, "choices", []) or []
    if not choices:
        raise PlannerError("empty_model_response")
    return _field(choices[0], "message")


def _strict_packet(raw):
    if isinstance(raw, str):
        content = raw.strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.IGNORECASE).strip()
        try:
            raw = json.loads(content)
        except json.JSONDecodeError as exc:
            if content.startswith(("{", "[")):
                LOG.warning("Planner packet JSON parse_failed=true parser_error=%s", exc.msg)
                raise PlannerError("json_parse_failed") from None
            LOG.info("Planner packet JSON parse_failed=true recovered_as_plain_text=true")
            raw = {"spoken_reply": content}
    if isinstance(raw, str):
        raw = {"spoken_reply": raw}
    if not isinstance(raw, dict):
        raise PlannerError("invalid_packet_shape")
    # Keep the typed packet internally while tolerating natural text and
    # harmless model schema variations at the API boundary.
    reply = next((raw.get(key) for key in
                  ("spoken_reply", "reply", "reply_text", "text", "answer", "message", "response")
                  if isinstance(raw.get(key), str) and raw.get(key).strip()), None)
    if not isinstance(reply, str) or not reply.strip() or len(reply) > 1200:
        raise PlannerError("invalid_spoken_reply")
    cited = raw.get("cited_facts", [])
    missing = raw.get("allowed_missing_claims", [])
    stance = raw.get("decision_stance", "neutral")
    if not isinstance(cited, list) or len(cited) > 12:
        cited = []
    normalized = []
    for item in cited:
        if not isinstance(item, dict) or set(item) != {"fact_id", "entities"}:
            continue
        if not isinstance(item["fact_id"], str) or not isinstance(item["entities"], list):
            continue
        if not all(isinstance(entity, str) and entity.strip() for entity in item["entities"]):
            continue
        normalized.append(CitedFact(item["fact_id"], item["entities"]))
    if not isinstance(missing, list) or not all(isinstance(x, str) for x in missing):
        missing = []
    missing = missing[:6]
    if stance not in {"warn", "caution", "neutral", "insufficient_data"}:
        stance = "neutral"
    return AdvicePacket(normalized, missing, stance, reply.strip())


def _safe_log_text(value, limit=180):
    text = " ".join(str(value or "").split())
    text = _SECRET_TEXT_RE.sub("[REDACTED]", text)
    if len(text) > limit:
        text = text[:limit] + "…"
    return text


def _safe_failure_reason(exc):
    reason = str(exc).strip() or type(exc).__name__
    return _safe_log_text(reason, limit=240)


def _facts_and_entities(tool_results):
    fact_ids = set()
    entities = set()
    numbers = []

    def walk(value, prefix):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"product", "party"} and isinstance(child, str) and child.strip():
                    entities.add(child.strip())
                if isinstance(child, (dict, list)):
                    walk(child, f"{prefix}.{key}")
                elif isinstance(child, (int, float)) and not isinstance(child, bool) and not key.endswith("_id") and key != "id" and "_ids." not in prefix:
                    numbers.append(child)
                    fact_ids.add(f"{prefix}.{key}")
                elif isinstance(child, str) and key not in {"status", "reason", "basis_note", "source", "purpose"}:
                    # Numeric tool values may be represented as strings by future tools.
                    if _NUMBER_RE.fullmatch(child.strip()):
                        numbers.append(child.strip())
                        fact_ids.add(f"{prefix}.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{prefix}.{index}")

    for name, result in tool_results.items():
        fact_ids.add(f"{name}.status")
        walk(result, name)
    return fact_ids, entities, numbers


def _numbers_in_text(text):
    return [format(value.normalize(), "f") for value in verifier.extract_numbers(text or "").values]


def _argument_is_grounded(value, user_numbers):
    try:
        number = Decimal(str(value)).normalize()
    except (InvalidOperation, ValueError):
        return False
    for token in user_numbers:
        try:
            if Decimal(token).normalize() == number:
                return True
        except InvalidOperation:
            continue
    return False


def _language_is_clean(reply, language, allowed_entities=()):
    return _language_is_clean_with_terms(reply, language, allowed_entities=allowed_entities)


def _language_is_clean_with_terms(reply, language, allowed_entities=(), allowed_code_mix_terms=()):
    cleaned = reply
    for entity in sorted((item for item in allowed_entities if item), key=len, reverse=True):
        cleaned = re.sub(re.escape(entity), "", cleaned, flags=re.IGNORECASE)
    terms = set(allowed_code_mix_terms)
    if language in {"ta-IN", "te-IN"}:
        terms.update(_BUSINESS_LOANWORDS)
    for term in sorted(terms, key=len, reverse=True):
        cleaned = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?![A-Za-z0-9_])",
                         "", cleaned, flags=re.IGNORECASE)
    if language == "ta-IN":
        return not re.search(r"[\u0C00-\u0C7F]|[A-Za-z]", cleaned)
    if language == "te-IN":
        return not re.search(r"[\u0B80-\u0BFF]|[A-Za-z]", cleaned)
    if language == "en-IN":
        return not re.search(r"[\u0B80-\u0BFF\u0C00-\u0C7F]", cleaned)
    return False


def detect_code_mix(text, language="en-IN"):
    """Identify the scripts present in the founder's current transcript."""
    value = text or ""
    tamil = bool(re.search(r"[\u0B80-\u0BFF]", value))
    telugu = bool(re.search(r"[\u0C00-\u0C7F]", value))
    english = bool(re.search(r"[A-Za-z]", value))
    if tamil and telugu:
        return "ta-te-mixed"
    if tamil and english:
        return "ta-en-mixed"
    if telugu and english:
        return "te-en-mixed"
    if tamil:
        return "ta-IN"
    if telugu:
        return "te-IN"
    if english:
        return "en-IN"
    return language if language in {"ta-IN", "te-IN", "en-IN"} else "unknown"


def code_mix_loanwords(text):
    """Return only known business loanwords the founder used in Latin script."""
    words = re.findall(r"(?<![A-Za-z])[A-Za-z]+(?:['’-][A-Za-z]+)?(?![A-Za-z])", text or "")
    return list(dict.fromkeys(word.casefold() for word in words
                              if word.casefold() in _BUSINESS_LOANWORDS))


def _has_disclosure(reply, language):
    folded = " ".join(reply.casefold().split())
    return any(phrase in folded for phrase in _DISCLOSURE[language])


def user_asks_about_ai(text, language):
    folded = " ".join((text or "").casefold().split())
    cues = {
        "en-IN": ("are you ai", "are you an ai", "are you human", "are you a person",
                  "are you real", "who are you", "what are you", "are you a bot"),
        "ta-IN": ("நீங்கள் யார்", "நீ யார்", "நீங்கள் மனிதரா", "நீ மனிதரா", "செயற்கை நுண்ணறிவு"),
        "te-IN": ("మీరు ఎవరు", "నువ్వు ఎవరు", "మీరు మనిషా", "నువ్వు మనిషివా", "కృత్రిమ మేధస్సు"),
    }
    return any(cue in folded for cue in cues[language])


def remove_unrequested_ai_disclosure(text, language):
    """Drop a standalone repeated self-introduction after the first turn."""
    sentences = re.split(r"(?<=[.!?।？！])\s+", (text or "").strip())
    kept = [sentence for sentence in sentences if sentence and not _has_disclosure(sentence, language)]
    result = " ".join(kept).strip()
    return re.sub(r"\s+([,;:.!?।？！])", r"\1", result)


def _numbers_with_basis(reply, user_request, tool_results, grounding_text=""):
    _fact_ids, _entities, tool_numbers = _facts_and_entities(tool_results)
    return [*_numbers_in_text(user_request), *_numbers_in_text(grounding_text), *tool_numbers]


_MONEY_CONTEXT = re.compile(
    r"(?:₹|\brs\.?|\brupees?\b|ரூபாய்|ரூபாய்கள்|రూపాయి|రూపాయలు)",
    re.IGNORECASE,
)


def _check_reply_numbers(reply, basis_numbers):
    """Check digits and monetary number-words without rejecting ordinary wording.

    The shared verifier also recognizes English/Tamil/Telugu number words. A
    conversational phrase such as “charge for one cup” is not a money claim,
    so only keep number-word matches that appear beside a currency marker.
    Arabic-digit tokens are still checked everywhere because models often omit
    the rupee symbol when restating an amount.
    """
    sanitized = reply
    spans = []
    for pattern in verifier._WORD_PATTERNS.values():
        if pattern:
            spans.extend((match.start(), match.end()) for match in pattern.finditer(reply))
    for start, end in sorted(spans, reverse=True):
        # A nearby currency symbol can belong to a different number. Only
        # retain number words directly adjacent to a currency marker.
        before, after = reply[:start], reply[end:]
        adjacent = (_MONEY_CONTEXT.search(before[-16:].rstrip()) and
                    re.search(r"(?:₹|\brs\.?|\brupees?|ரூபாய்|రూపాయి)\s*$", before, re.I)) or (
                    re.match(r"\s*(?:₹|rs\.?\b|rupees?\b|ரூபாய்|రూపాయి)", after, re.I))
        if not adjacent:
            sanitized = sanitized[:start] + (" " * (end - start)) + sanitized[end:]
    return verifier.check_numbers(sanitized, basis_numbers)


def _call_tool(name, args, *, founder_id, language, user_request, grounding_text, tool_results):
    if not isinstance(args, dict):
        raise PlannerError("invalid_tool_arguments")
    grounding_text = grounding_text or user_request
    user_numbers = set(_numbers_in_text(grounding_text))
    if name == "compute_product_margin":
        if set(args) != {"product", "unit", "selling_price"}:
            raise PlannerError("invalid_margin_arguments")
        product = args["product"]
        if not isinstance(product, str) or not product.strip() or product.casefold() not in grounding_text.casefold():
            raise PlannerError("ungrounded_product")
        unit = args["unit"]
        if not isinstance(unit, str) or not unit.strip() or unit.casefold() not in grounding_text.casefold():
            raise PlannerError("ungrounded_unit")
        if not _argument_is_grounded(args["selling_price"], user_numbers):
            raise PlannerError("ungrounded_selling_price")
        return decision_tools.compute_product_margin(founder_id, product, args["selling_price"], args["unit"])
    if name == "simulate_decision":
        required = {"order_cost", "customer_payment_amount", "customer_payment_days", "supplier_due_days"}
        if set(args) != required:
            raise PlannerError("invalid_simulation_arguments")
        for key in required:
            if not _argument_is_grounded(args[key], user_numbers):
                raise PlannerError(f"ungrounded_{key}")
        return decision_tools.simulate_decision(
            founder_id, order_cost=args["order_cost"],
            customer_payment_amount=args["customer_payment_amount"],
            customer_payment_days=args["customer_payment_days"],
            supplier_due_days=args["supplier_due_days"],
        )
    if name == "draft_message":
        if set(args) != {"recipient"} or not isinstance(args["recipient"], str):
            raise PlannerError("invalid_draft_arguments")
        simulation = tool_results.get("simulate_decision")
        if not simulation or simulation.get("status") not in {"ok", "incomplete"} or simulation.get("cash_gap", 0) <= 0:
            raise PlannerError("draft_requires_positive_cash_gap")
        recipient = args["recipient"].strip()
        if recipient.casefold() not in grounding_text.casefold() and recipient.casefold() not in {"supplier", "vendor", "customer", "client"}:
            raise PlannerError("ungrounded_recipient")
        return decision_tools.draft_message(
            recipient=recipient, advance_amount=simulation["cash_gap"], language=language,
        )
    raise PlannerError("unknown_tool")


def _tool_result_basis(tool_results):
    fact_ids, entities, _numbers = _facts_and_entities(tool_results)
    return fact_ids, entities


def _founder_has_business_records(founder_id):
    db = store._connect()
    try:
        for table in ("entries", "product_costs", "business_cash_positions", "business_commitments"):
            if db.execute(f"SELECT 1 FROM {table} WHERE founder_id = ? LIMIT 1", (founder_id,)).fetchone():
                return True
        return False
    finally:
        db.close()


def _polarity_basis(tool_results, language):
    simulation = tool_results.get("simulate_decision") or {}
    current = simulation.get("current_cash")
    projected = simulation.get("projected_cash_before_customer_payment")
    if current is None or projected is None or projected == current:
        return {"polarity_signals": []}
    terms = {
        "en-IN": ["cash", "cash balance"],
        "ta-IN": ["பண இருப்பு", "பணம்"],
        "te-IN": ["నగదు నిల్వ", "నగదు"],
    }[language]
    return {"polarity_signals": [{"terms": terms, "change": projected - current}]}


def _context_entities(value):
    found = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"item", "product", "person", "party"} and isinstance(child, str) and child.strip():
                found.append(child.strip())
            else:
                found.extend(_context_entities(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_context_entities(child))
    return found


def _check_packet(packet, *, language, user_request, tool_results, founder_id=None,
                  grounding_text="", require_disclosure=False, allowed_language_entities=(),
                  allowed_code_mix_terms=()):
    _fact_ids, grounded_entities, _ = _facts_and_entities(tool_results)
    language_entities = [*grounded_entities, *allowed_language_entities]
    entity_basis = " ".join([user_request or "", grounding_text or "", *language_entities])
    for fact in packet.cited_facts:
        for entity in fact.entities:
            if not verifier.contains_entity(entity_basis, entity):
                reason = _safe_log_text(entity, limit=60)
                LOG.warning("Verifier rejected rule=entities token=%s", reason)
                raise PlannerError(f"verifier_rule=entities; reason=unknown_entity:{reason}")
    basis_numbers = _numbers_with_basis(
        packet.spoken_reply, user_request, tool_results, grounding_text
    )
    numeric_check = _check_reply_numbers(packet.spoken_reply, basis_numbers)
    language_check = _language_is_clean_with_terms(
        packet.spoken_reply, language, language_entities, allowed_code_mix_terms
    )
    household_check = not any(
        term in packet.spoken_reply.casefold()
        for terms in _HOUSEHOLD_TERMS.values() for term in terms
    )
    if not numeric_check.passed:
        failures = ",".join(numeric_check.violations[:8]) or "number_check_failed"
        raise PlannerError(f"verifier_rule=numbers; reason={failures}")
    if not household_check:
        raise PlannerError("verifier_rule=household_savings; reason=disallowed_household_advice")
    if not language_check:
        unexpected = re.findall(r"[A-Za-z]+|[\u0B80-\u0BFF]+|[\u0C00-\u0C7F]+", packet.spoken_reply)
        candidates = [word for word in unexpected if
                      (language == "ta-IN" and re.search(r"[A-Za-z\u0C00-\u0C7F]", word)) or
                      (language == "te-IN" and re.search(r"[A-Za-z\u0B80-\u0BFF]", word)) or
                      (language == "en-IN" and re.search(r"[\u0B80-\u0BFF\u0C00-\u0C7F]", word))]
        known = {str(x).casefold() for x in (*language_entities, *allowed_code_mix_terms)}
        token = next((word for word in candidates if word.casefold() not in known
                      and word.casefold() not in _BUSINESS_LOANWORDS), "mixed_script")
        reason = _safe_log_text(token, limit=60)
        LOG.warning("Verifier rejected rule=language language=%s token=%s", language, reason)
        raise PlannerError(f"verifier_rule=language; reason=selected_language_mismatch:{reason}")
    return [
        {"name": "numbers", **numeric_check.as_dict()},
        {"name": "household_savings", "passed": household_check},
        {"name": "language", "passed": language_check},
    ]


def _single_plan(client, *, founder_id, language, user_request, offline_context,
                 conversation_history=(), current_state=None, pending_facts=None,
                 grounding_text="", tool_grounding_text=None,
                 require_disclosure=False, first_turn_intro=False,
                 prior_issue=None, token_usage=None):
    language_name = {"ta-IN": "Tamil", "te-IN": "Telugu", "en-IN": "English"}[language]
    input_code_mix = detect_code_mix(user_request, language)
    loanwords = code_mix_loanwords(user_request) if input_code_mix.endswith("-mixed") else []
    mix_style = (
        "Mirror the founder's English business loanwords from this turn where they fit. Keep English loanwords in Latin script and the Tamil/Telugu grammar in native script; do not romanize Indic words. "
        if loanwords else
        "Keep to the selected language and do not add unnecessary English loanwords. "
    )
    disclosure = (
        "This is the first reply in this session: use one brief greeting that says Saakh is an AI business partner, then ask about today's sales or a business decision. Do not introduce yourself twice. "
        if first_turn_intro else
        "The session already disclosed that Saakh is an AI. Do not introduce yourself again. If the current user directly asks who or what Saakh is, answer honestly and briefly. "
        if require_disclosure else
        "The session already disclosed that Saakh is an AI. Do not introduce yourself again unless the current user directly asks who or what Saakh is. "
    )
    system = (
        f"You are Saakh, an AI co-founder-style conversation partner for a small business owner. Speak in natural {language_name} ({language}) as the base language; write its Indic words in native script. "
        f"{disclosure}"
        f"{mix_style}"
        "The CURRENT user message is the active turn and has priority. Answer it now. Earlier user and assistant messages are context only; never answer an older unanswered question instead of the current message. Pending facts are background only unless the current message clearly continues that exact entry. "
        "Use one to three crisp spoken sentences. Answer the founder's current question first with a practical takeaway. "
        "Use Python tool results for the insight, then mention one missing detail only if it sharpens the answer. "
        "Never ask generic cash-flow or business-priority questions, or repeat a previous question. "
        "For a credit order with enough stated inputs, call simulate_decision and, for a positive gap, draft_message. "
        "A requested WhatsApp draft may be longer. "
        "Match the owner's emotional energy: calm and direct for stress, urgency, losses or tight cash, with no jokes. Use light humor only for clearly casual turns. Never mock the owner or money figures. Ask at most one useful follow-up. Never use a menu. "
        "Never advise about household or personal savings. Never do arithmetic or invent rupee amounts. Call deterministic Python tools for calculations and use their returned numbers. "
        "Tool arguments must use only amounts, quantities, products, units, recipients, and timing explicitly present in the conversation or known business records. If a required value is missing, do not guess; ask naturally. "
        "Use product-margin tools only with an actual recorded unit cost, and the order simulation only with all user-stated order and timing details. "
        "Call the WhatsApp draft tool only after Python reports a positive cash gap. Never claim a customer payment is guaranteed. "
        "Return exactly one JSON object with keys cited_facts, allowed_missing_claims, decision_stance, spoken_reply. Cited facts may be empty. "
        "The spoken reply must sound like a thoughtful friend who understands small business, not a phone menu. Leave decisions to the owner."
    )
    user = {
        "selected_language": language,
        "current_turn_code_mix": input_code_mix,
        "business_loanwords_to_mirror": loanwords,
        "session_stage": offline_context.get("stage") if isinstance(offline_context, dict) else None,
        "CURRENT_USER_MESSAGE_TO_ANSWER_NOW": user_request,
        "older_history_is_context_only": True,
        "business_insight_context": offline_context,
        "pending_extracted_facts_not_yet_saved": pending_facts,
        "current_known_business_state_and_recent_entries": current_state or {},
    }
    if prior_issue:
        user["verification_feedback"] = prior_issue
    history = [
        item for item in list(conversation_history)[-HISTORY_MESSAGE_LIMIT:]
        if isinstance(item, dict) and item.get("role") in {"user", "assistant"}
        and isinstance(item.get("content"), str)
    ]
    history_trace = [
        {"role": item["role"], "excerpt": _safe_log_text(item["content"], limit=100)}
        for item in history[-10:]
    ]
    LOG.info("Planner message routing current_user_turn=%r history_messages=%s",
             _safe_log_text(user_request), json.dumps(history_trace, ensure_ascii=False))
    messages = [
        {"role": "system", "content": system},
        *history,
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]
    tool_results = {}
    token_usage = token_usage if token_usage is not None else usage_meter.empty_token_usage()
    used = 0
    for _ in range(MAX_TOOL_CALLS + 2):
        response = client.complete(messages=messages, tools=TOOL_SCHEMAS,
                                   tool_choice="auto", response_format=_ADVICE_JSON)
        message = _response_message(response)
        calls = _field(message, "tool_calls", []) or []
        content = _field(message, "content")
        usage_meter.add_token_usage(
            token_usage,
            usage_meter.response_token_usage(
                response, messages,
                {"content": content, "tool_calls": [
                    {"name": _field(_field(call, "function"), "name"),
                     "arguments": _field(_field(call, "function"), "arguments", "{}")}
                    for call in calls
                ]},
            ),
        )
        if not calls:
            if not isinstance(content, str):
                raise PlannerError("missing_packet_content")
            packet = _strict_packet(content)
            try:
                checks = _check_packet(
                    packet, language=language, user_request=user_request,
                    tool_results=tool_results, founder_id=founder_id,
                    grounding_text=grounding_text, require_disclosure=require_disclosure,
                    allowed_language_entities=(_context_entities(current_state or {}) +
                                               _context_entities(pending_facts or {})),
                    allowed_code_mix_terms=loanwords,
                )
            except PlannerError as exc:
                exc.tool_results = tool_results
                raise
            simulation = tool_results.get("simulate_decision") or {}
            gap = simulation.get("cash_gap")
            if gap and gap > 0 and not _argument_is_grounded(gap, _numbers_in_text(packet.spoken_reply)):
                # A valid but unhelpfully vague model answer must not hide a
                # computed warning. The replacement uses only the tool result.
                LOG.info("Planner reply replaced rule=missing_computed_cash_gap")
                packet = AdvicePacket(packet.cited_facts, packet.allowed_missing_claims,
                                      "warn", cash_gap_reply(simulation, language))
                checks = _check_packet(packet, language=language, user_request=user_request,
                                       tool_results=tool_results, founder_id=founder_id,
                                       grounding_text=grounding_text,
                                       allowed_language_entities=(_context_entities(current_state or {}) +
                                                                  _context_entities(pending_facts or {})),
                                       allowed_code_mix_terms=loanwords)
            return packet, tool_results, checks
        if used + len(calls) > MAX_TOOL_CALLS:
            raise PlannerError("too_many_tool_calls")
        assistant_calls = []
        for index, call in enumerate(calls):
            function = _field(call, "function")
            assistant_calls.append({
                "id": _field(call, "id", f"call_{used + index + 1}"),
                "type": "function",
                "function": {"name": _field(function, "name"), "arguments": _field(function, "arguments", "{}")},
            })
        messages.append({"role": "assistant", "content": content, "tool_calls": assistant_calls})
        for call, raw in zip(calls, assistant_calls):
            function = _field(call, "function")
            name = _field(function, "name")
            raw_args = _field(function, "arguments", "{}")
            try:
                arguments = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                result = _call_tool(
                    name, arguments, founder_id=founder_id, language=language,
                    user_request=user_request,
                    grounding_text=tool_grounding_text or grounding_text,
                    tool_results=tool_results,
                )
                tool_results[name] = result
            except (PlannerError, ValueError, TypeError, json.JSONDecodeError) as exc:
                LOG.warning("Planner tool input rejected tool=%s reason=%s json_parse_failed=%s",
                            name, _safe_failure_reason(exc),
                            isinstance(exc, json.JSONDecodeError) or "json_parse" in str(exc))
                result = {"status": "tool_input_rejected", "reason": "input_not_grounded_or_invalid"}
            messages.append({"role": "tool", "tool_call_id": raw["id"],
                             "content": json.dumps(result, ensure_ascii=False)})
            used += 1
    raise PlannerError("planner_turn_limit")


def plan_advice(
    founder_id: int,
    *,
    language: str,
    user_request: str,
    offline_reply: str,
    client=None,
    offline_context=None,
    conversation_history=(),
    current_state=None,
    pending_facts=None,
    grounding_text="",
    tool_grounding_text=None,
    require_disclosure=True,
    first_turn_intro=False,
):
    """Plan, run deterministic tools, verify, retry once, or return offline text."""
    started = time.perf_counter()
    if client is None:
        try:
            client = SarvamPlannerClient()
        except Exception as exc:
            elapsed = round((time.perf_counter() - started) * 1000)
            LOG.warning("Planner client unavailable verifier_status=fallback latency_ms=%s reason=%s",
                        elapsed, _safe_failure_reason(exc))
            return {"verifier_status": "fallback", "latency_ms": elapsed,
                    "packet": asdict(AdvicePacket([], [], "insufficient_data", offline_reply)),
                    "tool_results": {}, "verifier_checks": [],
                    "failure_reason": _safe_failure_reason(exc),
                    "retries": 0, "usage": usage_meter.empty_token_usage()}

    last_error = "planner_failed"
    retained_tools = {}
    token_usage = usage_meter.empty_token_usage()
    retries = 0
    for attempt in range(2):
        retries = attempt
        try:
            packet, results, checks = _single_plan(
                client, founder_id=founder_id, language=language,
                user_request=user_request, offline_context=offline_context,
                conversation_history=conversation_history, current_state=current_state,
                pending_facts=pending_facts, grounding_text=grounding_text,
                tool_grounding_text=tool_grounding_text,
                require_disclosure=require_disclosure,
                first_turn_intro=first_turn_intro,
                prior_issue=last_error if attempt else None,
                token_usage=token_usage,
            )
            elapsed = round((time.perf_counter() - started) * 1000)
            LOG.info("Planner verifier_status=verified latency_ms=%s retries=%s", elapsed, attempt)
            return {"verifier_status": "verified", "latency_ms": elapsed,
                    "packet": asdict(packet), "tool_results": results,
                    "verifier_checks": checks, "retries": attempt,
                    "failure_reason": None, "usage": token_usage}
        except Exception as exc:
            retained_tools.update(getattr(exc, "tool_results", {}))
            last_error = _safe_failure_reason(exc)
            json_failed = any(cue in last_error.casefold() for cue in ("json_parse", "invalid_packet_json"))
            verifier_rule = re.search(r"verifier_rule=([a-z_]+)", last_error)
            LOG.warning(
                "Planner attempt failed attempt=%s reason=%s json_parse_failed=%s verifier_rule=%s",
                attempt + 1, last_error, json_failed,
                verifier_rule.group(1) if verifier_rule else "none",
            )
            # Retry malformed or unverifiable model output once. Provider/API
            # exceptions have no useful feedback for a second paid request.
            if not isinstance(exc, PlannerError):
                break

    elapsed = round((time.perf_counter() - started) * 1000)
    LOG.warning("Planner verifier_status=fallback latency_ms=%s final_reason=%s",
                elapsed, last_error)
    fallback_reply = cash_gap_reply(retained_tools.get("simulate_decision"), language) or offline_reply
    return {"verifier_status": "fallback", "latency_ms": elapsed,
            "packet": asdict(AdvicePacket([], [], "insufficient_data", fallback_reply)),
            "tool_results": retained_tools, "verifier_checks": [], "retries": retries,
            "failure_reason": last_error, "usage": token_usage}
