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

from app import decision_tools, store, verifier

LOG = logging.getLogger(__name__)
MODEL = "sarvam-105b-conversations"
MAX_TOOL_CALLS = 3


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
            max_tokens=700,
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
_NUMBER_RE = re.compile(r"(?<!\w)[-+]?(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?(?!\w)")
_DISCLOSURE = {
    "en-IN": ("i am saakh, an ai assistant", "i'm saakh, an ai assistant", "saakh is an ai assistant"),
    "ta-IN": ("நான் சாக், ஒரு செயற்கை நுண்ணறிவு உதவியாளர்", "நான் சாக் என்ற செயற்கை நுண்ணறிவு"),
    "te-IN": ("నేను సాఖ్, ఒక కృత్రిమ మేధస్సు సహాయకుడిని", "సాఖ్ ఒక కృత్రిమ మేధస్సు సహాయకుడు"),
}
_HOUSEHOLD_TERMS = {
    "en-IN": ("household savings", "family savings", "personal savings", "save at home", "household budget"),
    "ta-IN": ("குடும்ப சேமிப்பு", "வீட்டு சேமிப்பு", "குடும்ப பணம்"),
    "te-IN": ("కుటుంబ పొదుపు", "ఇంటి పొదుపు", "కుటుంబ డబ్బు"),
}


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
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raise PlannerError("invalid_packet_json") from None
    if not isinstance(raw, dict) or set(raw) != {
        "cited_facts", "allowed_missing_claims", "decision_stance", "spoken_reply"
    }:
        raise PlannerError("invalid_packet_shape")
    cited = raw["cited_facts"]
    missing = raw["allowed_missing_claims"]
    stance = raw["decision_stance"]
    reply = raw["spoken_reply"]
    if not isinstance(cited, list) or len(cited) > 12:
        raise PlannerError("invalid_citations")
    normalized = []
    for item in cited:
        if not isinstance(item, dict) or set(item) != {"fact_id", "entities"}:
            raise PlannerError("invalid_citation_shape")
        if not isinstance(item["fact_id"], str) or not isinstance(item["entities"], list):
            raise PlannerError("invalid_citation_types")
        if not all(isinstance(entity, str) and entity.strip() for entity in item["entities"]):
            raise PlannerError("invalid_citation_entity")
        normalized.append(CitedFact(item["fact_id"], item["entities"]))
    if not isinstance(missing, list) or len(missing) > 6 or not all(isinstance(x, str) for x in missing):
        raise PlannerError("invalid_missing_claims")
    if stance not in {"warn", "caution", "neutral", "insufficient_data"}:
        raise PlannerError("invalid_decision_stance")
    if not isinstance(reply, str) or not reply.strip() or len(reply) > 1200:
        raise PlannerError("invalid_spoken_reply")
    return AdvicePacket(normalized, missing, stance, reply.strip())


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
    values = []
    for token in _NUMBER_RE.findall(text or ""):
        values.append(token.replace(",", ""))
    return values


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
    cleaned = reply
    for entity in sorted((item for item in allowed_entities if item), key=len, reverse=True):
        cleaned = re.sub(re.escape(entity), "", cleaned, flags=re.IGNORECASE)
    if language == "ta-IN":
        return not re.search(r"[\u0C00-\u0C7F]|[A-Za-z]", cleaned)
    if language == "te-IN":
        return not re.search(r"[\u0B80-\u0BFF]|[A-Za-z]", cleaned)
    if language == "en-IN":
        return not re.search(r"[\u0B80-\u0BFF\u0C00-\u0C7F]", cleaned)
    return False


def _has_disclosure(reply, language):
    folded = " ".join(reply.casefold().split())
    return any(phrase in folded for phrase in _DISCLOSURE[language])


def _numbers_with_basis(reply, user_request, tool_results):
    _fact_ids, _entities, tool_numbers = _facts_and_entities(tool_results)
    return [*_numbers_in_text(user_request), *tool_numbers]


def _call_tool(name, args, *, founder_id, language, user_request, tool_results):
    if not isinstance(args, dict):
        raise PlannerError("invalid_tool_arguments")
    user_numbers = set(_numbers_in_text(user_request))
    if name == "compute_product_margin":
        if set(args) != {"product", "unit", "selling_price"}:
            raise PlannerError("invalid_margin_arguments")
        product = args["product"]
        if not isinstance(product, str) or not product.strip() or product.casefold() not in user_request.casefold():
            raise PlannerError("ungrounded_product")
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
        if recipient.casefold() not in user_request.casefold() and recipient.casefold() not in {"supplier", "vendor"}:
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


def _check_packet(packet, *, language, user_request, tool_results, founder_id, allowed_language_entities=()):
    fact_ids, grounded_entities, _ = _facts_and_entities(tool_results)
    used_fact_ids = {fact.fact_id for fact in packet.cited_facts}
    if not used_fact_ids.issubset(fact_ids):
        raise PlannerError("unverified_fact_citation")
    packet_entities = [entity for fact in packet.cited_facts for entity in fact.entities]
    if any(entity.casefold() not in {item.casefold() for item in grounded_entities} for entity in packet_entities):
        raise PlannerError("unverified_entity_source")
    missing_codes = {
        result.get("reason") for result in tool_results.values()
        if isinstance(result, dict) and result.get("reason")
    }
    if any(claim not in missing_codes for claim in packet.allowed_missing_claims):
        raise PlannerError("unverified_missing_claim")

    basis_numbers = _numbers_with_basis(packet.spoken_reply, user_request, tool_results)
    numeric_check = verifier.check_numbers(packet.spoken_reply, basis_numbers)
    entity_check = verifier.check_entities(packet_entities, store.DB_PATH)
    has_records = _founder_has_business_records(founder_id)
    absence_check = verifier.check_false_absence(packet.spoken_reply, packet.allowed_missing_claims, has_records)
    polarity_check = verifier.check_polarity(packet.spoken_reply, _polarity_basis(tool_results, language))
    if not all((numeric_check.passed, entity_check.passed, absence_check.passed, polarity_check.passed)):
        raise PlannerError("verifier_rejected_reply")
    if not _language_is_clean(packet.spoken_reply, language, allowed_language_entities):
        raise PlannerError("reply_language_mismatch")
    if not _has_disclosure(packet.spoken_reply, language):
        raise PlannerError("ai_disclosure_missing")
    if any(term in packet.spoken_reply.casefold() for term in _HOUSEHOLD_TERMS[language]):
        raise PlannerError("household_money_advice_rejected")

    simulation = tool_results.get("simulate_decision")
    if simulation and simulation.get("status") in {"ok", "incomplete"}:
        expected = "warn" if simulation.get("warning") else "neutral"
        if packet.decision_stance != expected and not (simulation.get("status") == "incomplete" and packet.decision_stance == "caution"):
            raise PlannerError("decision_stance_mismatch")
    return [numeric_check.as_dict(), entity_check.as_dict(), absence_check.as_dict(), polarity_check.as_dict()]


def _single_plan(client, *, founder_id, language, user_request, offline_context, prior_issue=None):
    system = (
        f"You are Saakh's business-record planner. Respond only in {language}. Saakh is an AI; disclose that in spoken_reply. "
        "Never advise about household or personal savings. Never do arithmetic: call the deterministic tools for calculations. "
        "Tool arguments must use only numbers and entities explicitly present in the user's message. If a required value is missing, do not guess. "
        "Use the tools for actual recorded product cost, proposed credit order cash gap, and a WhatsApp advance-request draft. "
        "Do not call draft_message unless simulation returned a positive cash gap. The draft tool computes no amount; it receives the computed gap from code. "
        "Return exactly one JSON object with keys cited_facts (objects with fact_id and entities), allowed_missing_claims, decision_stance, spoken_reply. "
        "Cited fact IDs must be paths in tool output; cite entities only when those exact entities came from a tool result. "
        "The spoken reply must be short, kind, respectful, and leave the decision to the business owner. Do not invent numbers or claims."
    )
    user = {"selected_language": language, "business_request": user_request,
            "recorded_insight_context": offline_context}
    if prior_issue:
        user["verification_feedback"] = prior_issue
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]
    tool_results = {}
    used = 0
    for _ in range(MAX_TOOL_CALLS + 2):
        response = client.complete(messages=messages, tools=TOOL_SCHEMAS,
                                   tool_choice="auto", response_format=_ADVICE_JSON)
        message = _response_message(response)
        calls = _field(message, "tool_calls", []) or []
        content = _field(message, "content")
        if not calls:
            if not isinstance(content, str):
                raise PlannerError("missing_packet_content")
            packet = _strict_packet(content)
            checks = _check_packet(packet, language=language, user_request=user_request,
                                   tool_results=tool_results, founder_id=founder_id)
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
                result = _call_tool(name, arguments, founder_id=founder_id,
                                    language=language, user_request=user_request,
                                    tool_results=tool_results)
                tool_results[name] = result
            except (PlannerError, ValueError, TypeError, json.JSONDecodeError):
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
):
    """Plan, run deterministic tools, verify, retry once, or return offline text."""
    started = time.perf_counter()
    if client is None:
        try:
            client = SarvamPlannerClient()
        except Exception as exc:
            elapsed = round((time.perf_counter() - started) * 1000)
            LOG.info("Planner verifier_status=fallback latency_ms=%s reason=%s", elapsed, type(exc).__name__)
            return {"verifier_status": "fallback", "latency_ms": elapsed,
                    "packet": asdict(AdvicePacket([], [], "insufficient_data", offline_reply)),
                    "tool_results": {}, "verifier_checks": []}

    last_error = "planner_failed"
    for attempt in range(2):
        try:
            packet, results, checks = _single_plan(
                client, founder_id=founder_id, language=language,
                user_request=user_request, offline_context=offline_context,
                prior_issue=last_error if attempt else None,
            )
            elapsed = round((time.perf_counter() - started) * 1000)
            LOG.info("Planner verifier_status=verified latency_ms=%s retries=%s", elapsed, attempt)
            return {"verifier_status": "verified", "latency_ms": elapsed,
                    "packet": asdict(packet), "tool_results": results,
                    "verifier_checks": checks, "retries": attempt}
        except Exception as exc:
            # Provider error text may contain request details; only log the class.
            last_error = type(exc).__name__
            LOG.info("Planner verification attempt=%s failed reason=%s", attempt + 1, last_error)

    elapsed = round((time.perf_counter() - started) * 1000)
    LOG.info("Planner verifier_status=fallback latency_ms=%s", elapsed)
    return {"verifier_status": "fallback", "latency_ms": elapsed,
            "packet": asdict(AdvicePacket([], [], "insufficient_data", offline_reply)),
            "tool_results": {}, "verifier_checks": [], "retries": 1}
