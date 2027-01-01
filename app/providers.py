"""The live model chain, config.LLM_CHAIN. Templates remain the last resort.

Every model speaks the Gemini Interactions format used by app.agent, so the tools, the prompt and the
number verifier are the same whichever model answers.
"""

import json
import logging
import os
import threading
import time

from app import config, failures, gemini

LOG = logging.getLogger(__name__)
FAILURES_TO_OPEN = 2
COOLDOWN_SECONDS = 60


class Breaker:
    """Skips Gemini for a while once it keeps failing, so callers do not wait for it every turn.

    Failures in a row are counted for Gemini as a whole and for each model: when every Gemini
    model is down all are skipped, and when one is down only that one is.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._failures = {}
        self._resumes_at = {}

    def allows(self, model):
        return all(time.monotonic() >= self._resumes_at.get(key, 0) for key in ("gemini", model))

    def record(self, model, ok):
        with self._lock:
            for key in ("gemini", model):
                if ok:
                    self._failures.pop(key, None)
                    continue
                # Kept after the pause, so one more failure on the retry skips it again.
                self._failures[key] = self._failures.get(key, 0) + 1
                if self._failures[key] >= FAILURES_TO_OPEN:
                    self._resumes_at[key] = time.monotonic() + COOLDOWN_SECONDS
                    LOG.warning("Circuit open: skipping %s for %s s after %s failures in a row",
                                key, COOLDOWN_SECONDS, self._failures[key])


breaker = Breaker()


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


def _ask_sarvam(model, payload, client=None):
    if client is None:
        from sarvamai import SarvamAI
        client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
    response = client.chat.completions_v2(
        model=model, messages=_chat_messages(payload), tool_choice="auto", reasoning_effort="none",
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


def _ask(model, payload):
    if not model.startswith("gemini-"):
        return _ask_sarvam(model, payload)
    limit = payload["generation_config"]["max_output_tokens"]
    try:
        result = gemini.request_interaction(
            {**payload, "model": model, "generation_config": gemini.generation_config(model, limit)},
            timeout=config.GEMINI_TIMEOUT_SECONDS)
    except gemini.GeminiError:
        breaker.record(model, ok=False)
        raise
    breaker.record(model, ok=True)
    return result


class Chain:
    """The models for one turn. Whoever answers first keeps the turn, because tool calls carry
    private signatures that another model would reject."""

    def __init__(self):
        self._start = 0

    def request(self, payload):
        """One model round. Raises GeminiError only when no model in the chain could answer."""
        kind = "busy"
        for index, model in enumerate(config.LLM_CHAIN):
            if index < self._start or (model.startswith("gemini-") and not breaker.allows(model)):
                continue
            started = time.perf_counter()
            try:
                result = _ask(model, payload)
            except Exception as exc:
                kind, status, reason = failures.classify(exc)
                LOG.warning("Model %s failed in %s ms kind=%s http=%s reason=%s", model,
                            round((time.perf_counter() - started) * 1000), kind, status, reason)
                continue
            LOG.info("Model %s answered in %s ms", model, round((time.perf_counter() - started) * 1000))
            self._start = index
            return {**result, "model": model}
        LOG.error("No model in LLM_CHAIN could answer.")
        # Status 0 so that the agent does not retry a chain that has already been tried.
        raise gemini.GeminiError(0, "Every configured model failed.", category=f"chain_{kind}")
