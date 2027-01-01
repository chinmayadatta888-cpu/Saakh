"""The live model chain: Gemini first, then Sarvam's chat model. Templates remain the last resort.

Both speak the Gemini Interactions format used by app.agent, so the tools, the prompt and the
number verifier are the same whichever model answers.
"""

import json
import logging
import os
import time

from app import config, failures, gemini, planner

LOG = logging.getLogger(__name__)
COOLDOWN_SECONDS = 60
_gemini_resumes_at = 0.0


def _text(step):
    return "".join(part.get("text", "") for part in step.get("content") or [] if isinstance(part, dict))


def _chat_messages(payload):
    """Interactions steps as chat messages. Gemini's private thought steps are left out."""
    messages = [{"role": "system", "content": payload["system_instruction"]}]
    for step in payload["input"]:
        kind = step.get("type")
        if kind == "function_call":
            call = {"id": step["id"], "type": "function", "function": {
                "name": step["name"], "arguments": json.dumps(step.get("arguments") or {}, ensure_ascii=False)}}
            if messages[-1].get("tool_calls"):
                messages[-1]["tool_calls"].append(call)
            else:
                messages.append({"role": "assistant", "content": "", "tool_calls": [call]})
        elif kind == "function_result":
            messages.append({"role": "tool", "tool_call_id": step["call_id"],
                             "content": "".join(part.get("text", "") for part in step["result"])})
        elif kind in ("user_input", "model_output") and _text(step):
            role = "user" if kind == "user_input" else "assistant"
            if messages[-1]["role"] == role and not messages[-1].get("tool_calls"):
                messages[-1]["content"] += "\n" + _text(step)
            else:
                messages.append({"role": role, "content": _text(step)})
    return messages


def _ask_sarvam(payload, client=None):
    if client is None:
        from sarvamai import SarvamAI
        client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
    response = client.chat.completions_v2(
        model=planner.MODEL, messages=_chat_messages(payload), tool_choice="auto", reasoning_effort="none",
        tools=[{"type": "function", "function": {k: v for k, v in tool.items() if k != "type"}}
               for tool in payload["tools"]],
        max_tokens=payload["generation_config"]["max_output_tokens"],
        request_options={"max_retries": 0, "timeout_in_seconds": config.CHAT_FALLBACK_TIMEOUT_SECONDS},
    )
    message = response.choices[0].message
    steps = []
    if message.content:
        steps.append(gemini.text_step("model_output", message.content))
    for call in message.tool_calls or []:
        try:
            arguments = json.loads(call.function.arguments or "{}")
        except ValueError:
            arguments = {}  # The tool rejects missing fields and tells the model which.
        steps.append({"type": "function_call", "id": call.id, "name": call.function.name, "arguments": arguments})
    usage = getattr(response, "usage", None)
    return {"steps": steps, "usage": {
        "total_input_tokens": getattr(usage, "prompt_tokens", None),
        "total_output_tokens": getattr(usage, "completion_tokens", None)}}


def request(payload):
    """One model round. Raises GeminiError only when the whole chain has failed."""
    global _gemini_resumes_at
    if time.monotonic() >= _gemini_resumes_at:
        try:
            return gemini.request_interaction(payload, timeout=config.GEMINI_TIMEOUT_SECONDS)
        except gemini.GeminiError as exc:
            kind, status, reason = failures.classify(exc)
            LOG.warning("Model %s failed kind=%s http=%s reason=%s; using %s",
                        payload["model"], kind, status, reason, planner.MODEL)
            if kind != "service":
                # A stalled or refused provider would delay every turn, so skip it for a while.
                _gemini_resumes_at = time.monotonic() + COOLDOWN_SECONDS
    started = time.perf_counter()
    try:
        result = _ask_sarvam(payload)
    except Exception as exc:
        kind, status, reason = failures.classify(exc)
        LOG.error("Model %s failed kind=%s http=%s reason=%s; no model is left",
                  planner.MODEL, kind, status, reason)
        # Status 0 so that the agent does not retry a chain that has already been tried.
        raise gemini.GeminiError(0, "Every configured model failed.", category=f"chain_{kind}") from None
    LOG.info("Model %s answered in %s ms", planner.MODEL, round((time.perf_counter() - started) * 1000))
    return result
