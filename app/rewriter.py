"""Native-language rewrite with a second deterministic verification pass."""

from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter
from dataclasses import asdict

from app import planner, store, usage as usage_meter, verifier

LOG = logging.getLogger(__name__)
SUPPORTED_NATIVE = {"ta-IN", "te-IN"}
_contains_entity = verifier.contains_entity
DISCLOSURE_TEXT = {
    "en-IN": "Hi, I'm Saakh, your AI business partner.",
    "ta-IN": "வணக்கம், நான் சாக், செயற்கை நுண்ணறிவு வணிகத் துணை.",
    "te-IN": "నమస్కారం, నేను సాఖ్, కృత్రిమ మేధస్సు వ్యాపార భాగస్వామిని.",
}


class RewriteError(ValueError):
    pass


def ensure_ai_disclosure(text: str, language: str, *, required=True) -> str:
    """Add the AI disclosure only when the session or user request calls for it."""
    sentences = re.split(r"(?<=[.!?।？！])\s+", (text or "").strip())
    unique = []
    saw_disclosure = False
    for sentence in sentences:
        if planner._has_disclosure(sentence, language):
            if saw_disclosure:
                continue
            saw_disclosure = True
        if sentence:
            unique.append(sentence)
    text = " ".join(unique).strip()
    if not required:
        return text
    if planner._has_disclosure(text, language):
        return text
    return f"{DISCLOSURE_TEXT[language]} {text.strip()}".strip()


def _strict_rewrite(content, draft_present):
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except json.JSONDecodeError:
            raise RewriteError("invalid_rewrite_json") from None
    expected = {"spoken_reply", "whatsapp_draft"}
    if not isinstance(content, dict) or set(content) != expected:
        raise RewriteError("invalid_rewrite_shape")
    spoken = content["spoken_reply"]
    draft = content["whatsapp_draft"]
    if not isinstance(spoken, str) or not spoken.strip() or len(spoken) > 1200:
        raise RewriteError("invalid_spoken_reply")
    if draft_present and (not isinstance(draft, str) or not draft.strip() or len(draft) > 1000):
        raise RewriteError("missing_whatsapp_rewrite")
    if not draft_present and draft is not None:
        raise RewriteError("unexpected_whatsapp_rewrite")
    return spoken.strip(), draft.strip() if isinstance(draft, str) else None


def _source_packet(packet):
    if hasattr(packet, "spoken_reply"):
        packet = asdict(packet)
    try:
        return planner._strict_packet(packet)
    except (planner.PlannerError, TypeError):
        raise RewriteError("invalid_source_packet") from None


def _same_numbers(source, rewritten):
    return Counter(planner._numbers_in_text(source)) == Counter(planner._numbers_in_text(rewritten))


def _source_draft(tool_results):
    tool = (tool_results or {}).get("draft_message")
    if not isinstance(tool, dict) or tool.get("status") not in {"ok", None}:
        return None
    message = tool.get("message")
    return message if isinstance(message, str) and message.strip() else None


def _verify_rewrite(source_packet, rewritten, source_draft, output_draft, *, language, tool_results,
                    founder_id, allowed_code_mix_terms=()):
    source_text = source_packet.spoken_reply
    basis_text = source_text + (" " + source_draft if source_draft else "")
    citation_entities = [entity for fact in source_packet.cited_facts for entity in fact.entities]
    source_entities = list(dict.fromkeys([
        *verifier.cited_known_entities(basis_text, store.DB_PATH),
        *(entity for entity in citation_entities if _contains_entity(basis_text, entity)),
    ]))
    allowed_entities = list(dict.fromkeys([*citation_entities, *source_entities]))

    if not _same_numbers(source_text, rewritten):
        raise RewriteError("spoken_numbers_changed")
    if source_draft and not _same_numbers(source_draft, output_draft or ""):
        raise RewriteError("draft_numbers_changed")
    for entity in source_entities:
        if _contains_entity(source_text, entity) and not _contains_entity(rewritten, entity):
            raise RewriteError(f"spoken_entity_changed:{entity}")
        if source_draft and _contains_entity(source_draft, entity) and not _contains_entity(output_draft, entity):
            raise RewriteError(f"draft_entity_changed:{entity}")

    translated_packet = planner.AdvicePacket(
        cited_facts=source_packet.cited_facts,
        allowed_missing_claims=source_packet.allowed_missing_claims,
        decision_stance=source_packet.decision_stance,
        spoken_reply=rewritten,
    )
    checks = planner._check_packet(
        translated_packet, language=language, user_request=basis_text,
        tool_results=tool_results or {}, founder_id=founder_id,
        allowed_language_entities=allowed_entities,
        allowed_code_mix_terms=allowed_code_mix_terms,
    )
    if output_draft is not None:
        allowed_numbers = planner._numbers_with_basis("", basis_text, tool_results or {})
        draft_numbers = verifier.check_numbers(output_draft, allowed_numbers)
        has_records = planner._founder_has_business_records(founder_id)
        draft_absence = verifier.check_false_absence(
            output_draft, source_packet.allowed_missing_claims, has_records
        )
        draft_polarity = verifier.check_polarity(
            output_draft, planner._polarity_basis(tool_results or {}, language)
        )
        if not all((draft_numbers.passed, draft_absence.passed, draft_polarity.passed)):
            raise RewriteError("draft_verifier_rejected")
        if not planner._language_is_clean_with_terms(
            output_draft, language, allowed_entities, allowed_code_mix_terms
        ):
            raise RewriteError("draft_language_mismatch")
        if any(term in output_draft.casefold() for term in planner._HOUSEHOLD_TERMS[language]):
            raise RewriteError("household_money_advice_rejected")
        checks.extend((draft_numbers.as_dict(), draft_absence.as_dict(), draft_polarity.as_dict()))

    translated_known_entities = verifier.cited_known_entities(
        rewritten + (" " + output_draft if output_draft else ""), store.DB_PATH
    )
    source_entity_set = {item.casefold() for item in source_entities}
    if any(item.casefold() not in source_entity_set for item in translated_known_entities):
        raise RewriteError("new_entity_in_translation")
    return checks


def rewrite_packet(packet, *, language, tool_results, founder_id, offline_reply,
                   user_transcript="", client=None, require_disclosure=True):
    """Rewrite verified English advice and draft into Tamil/Telugu, retry once."""
    started = time.perf_counter()
    token_usage = usage_meter.empty_token_usage()
    source = _source_packet(packet)
    source_draft = _source_draft(tool_results or {})
    if language == "en-IN":
        return {
            "rewrite_status": "skipped_en", "latency_ms": 0,
            "spoken_reply": source.spoken_reply, "whatsapp_draft": source_draft,
            "verifier_checks": [], "retries": 0, "usage": token_usage,
        }
    if language not in SUPPORTED_NATIVE:
        raise RewriteError("unsupported_language")

    input_code_mix = planner.detect_code_mix(user_transcript, language)
    loanwords = planner.code_mix_loanwords(user_transcript) if input_code_mix.endswith("-mixed") else []

    # The planner already speaks the requested language on simple native turns.
    # Verify that text and draft locally, then avoid a redundant paid rewrite.
    try:
        checks = _verify_rewrite(
            source, source.spoken_reply, source_draft, source_draft,
            language=language, tool_results=tool_results or {},
            founder_id=founder_id, allowed_code_mix_terms=loanwords,
        )
    except (RewriteError, planner.PlannerError) as exc:
        LOG.info("Direct native verification rejected language=%s reason=%s",
                 language, planner.rule_only(planner._safe_failure_reason(exc)))
    else:
        elapsed = round((time.perf_counter() - started) * 1000)
        LOG.info("Native rewrite status=direct_native language=%s latency_ms=%s", language, elapsed)
        return {"rewrite_status": "direct_native", "latency_ms": elapsed,
                "spoken_reply": source.spoken_reply, "whatsapp_draft": source_draft,
                "verifier_checks": checks, "retries": 0, "usage": token_usage}

    fallback = ensure_ai_disclosure(offline_reply, language, required=require_disclosure)
    if client is None:
        try:
            client = planner.SarvamPlannerClient()
        except Exception as exc:
            elapsed = round((time.perf_counter() - started) * 1000)
            LOG.info("Native rewrite status=fallback latency_ms=%s reason=%s", elapsed, type(exc).__name__)
            return {"rewrite_status": "fallback", "latency_ms": elapsed,
                    "spoken_reply": fallback, "whatsapp_draft": None,
                    "verifier_checks": [], "retries": 0, "usage": token_usage}

    source_payload = {
        "english_advice_packet": {
            "spoken_reply": source.spoken_reply,
            "decision_stance": source.decision_stance,
            "allowed_missing_claims": source.allowed_missing_claims,
            "cited_facts": [asdict(fact) for fact in source.cited_facts],
        },
        "english_whatsapp_draft": source_draft,
        "selected_language": language,
        "current_turn_code_mix": input_code_mix,
        "business_loanwords_to_mirror": loanwords,
        "founder_current_transcript": user_transcript,
    }
    system = (
        "Rewrite the verified English Saakh advice into the requested native language as its base language; use only listed English business loanwords when natural. "
        "Use one or two crisp spoken sentences, usually 15 to 30 words total; a requested WhatsApp draft may be longer. Do not repeat known facts or restate the user's message. Go straight to the insight, confirmation, or one sharp question. "
        "Mirror the founder's emotional energy: be calm, direct and serious for stress, losses or tight cash; use light friendly humor only for clearly casual or joking turns. Never mock the founder or treat money figures casually. "
        "When the current transcript is code-mixed, naturally keep its listed English business loanwords in Latin script while writing Tamil/Telugu grammar and Indic words in native script. Do not add other English or romanized Indic words. "
        "Preserve every amount, number, date, and cited business name exactly. "
        "Do not calculate, add facts, change the warning, or change who decides. Preserve the AI disclosure only when it appears in the verified source text; do not add or repeat it otherwise. "
        "Never advise on household or personal savings. Translate the WhatsApp draft too when one is provided; leave it null otherwise. "
        "Return exactly JSON with keys spoken_reply and whatsapp_draft."
    )
    last_error = "rewrite_failed"
    retries = 0
    for attempt in range(2):
        retries = attempt
        request_data = dict(source_payload)
        if attempt:
            request_data["verification_feedback"] = last_error
        try:
            messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(request_data, ensure_ascii=False)},
            ]
            response = client.complete(
                messages=messages,
                tools=None,
                tool_choice="none",
                response_format={"type": "json_object"},
            )
            message = planner._response_message(response)
            content = planner._field(message, "content")
            usage_meter.add_token_usage(
                token_usage,
                usage_meter.response_token_usage(response, messages, content or ""),
            )
            spoken, draft = _strict_rewrite(
                content, source_draft is not None
            )
            checks = _verify_rewrite(
                source, spoken, source_draft, draft, language=language,
                tool_results=tool_results or {}, founder_id=founder_id,
                allowed_code_mix_terms=loanwords,
            )
            elapsed = round((time.perf_counter() - started) * 1000)
            LOG.info("Native rewrite status=verified language=%s latency_ms=%s retries=%s",
                     language, elapsed, attempt)
            return {"rewrite_status": "verified", "latency_ms": elapsed,
                    "spoken_reply": spoken, "whatsapp_draft": draft,
                    "verifier_checks": checks, "retries": attempt, "usage": token_usage}
        except Exception as exc:
            last_error = planner._safe_failure_reason(exc) if isinstance(
                exc, (RewriteError, planner.PlannerError)
            ) else type(exc).__name__
            LOG.info("Native rewrite attempt=%s failed reason=%s", attempt + 1, planner.rule_only(last_error))
            if not isinstance(exc, (RewriteError, planner.PlannerError)):
                break

    elapsed = round((time.perf_counter() - started) * 1000)
    LOG.info("Native rewrite status=fallback language=%s latency_ms=%s", language, elapsed)
    return {"rewrite_status": "fallback", "latency_ms": elapsed,
            "spoken_reply": fallback, "whatsapp_draft": None,
            "verifier_checks": [], "retries": retries, "usage": token_usage}
