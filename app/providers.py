"""The live model chain, config.LLM_CHAIN. Templates remain the last resort.

Every model speaks the Gemini Interactions format used by app.agent, so the tools, the prompt and the
number verifier are the same whichever model answers.
"""

import json
import logging
import threading
import time

from app import config, failures, gemini, live, paid, sarvam

LOG = logging.getLogger(__name__)
FAILURES_TO_OPEN = 2
COOLDOWN_SECONDS = 60


class Breaker:
    """Skips a model for a while once it keeps failing, so callers do not wait for it every turn.

    Failures in a row are counted for each provider and for each model: when every Gemini model
    is down all of them are skipped, and when one is down only that one is.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._failures = {}
        self._resumes_at = {}

    @staticmethod
    def _keys(model):
        return model.partition("-")[0], model

    def allows(self, model):
        return all(time.monotonic() >= self._resumes_at.get(key, 0) for key in self._keys(model))

    def record(self, model, ok):
        with self._lock:
            for key in self._keys(model):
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


def _ask_sarvam(model, payload, client=None, on_text=None):
    """Ask Sarvam and collect its stream. `on_text(model, text)` gets each piece as it arrives."""
    if client is None:
        client = sarvam.client()
    stream = client.chat.completions_v2(
        model=model, messages=_chat_messages(payload), reasoning_effort="none",
        tool_choice="none" if payload.get("answer_now") else "required" if payload.get("must_use_a_tool") else "auto",
        tools=[{"type": "function", "function": {k: v for k, v in tool.items() if k != "type"}}
               for tool in payload["tools"]],
        parallel_tool_calls=True, stream=True, stream_options={"include_usage": True},
        max_tokens=payload["generation_config"]["max_output_tokens"],
        request_options={"max_retries": 0, "timeout_in_seconds": config.CHAT_FALLBACK_TIMEOUT_SECONDS},
    )
    text, calls, usage, finished = "", {}, None, None
    for chunk in stream:
        usage = getattr(chunk, "usage", None) or usage
        for choice in chunk.choices or []:
            finished = choice.finish_reason or finished
            if choice.delta.content:
                text += choice.delta.content
                if on_text:
                    on_text(model, choice.delta.content)
            for part in choice.delta.tool_calls or []:
                call = calls.setdefault(part.index, {"id": None, "name": "", "arguments": ""})
                call["id"] = part.id or call["id"]
                call["name"] += (part.function and part.function.name) or ""
                call["arguments"] += (part.function and part.function.arguments) or ""
    if finished is None:
        raise gemini.GeminiError(0, "The reply stream ended early.", category="stream_ended")
    steps = [gemini.text_step("model_output", text)] if text else []
    for index in sorted(calls):
        call = calls[index]
        try:
            arguments = json.loads(call["arguments"] or "{}")
        except ValueError:
            arguments = {}  # The tool rejects missing fields and tells the model which.
        steps.append({"type": "function_call", "id": call["id"], "name": call["name"], "arguments": arguments})
    return {"steps": steps, "status": "incomplete" if finished == "length" else "completed", "usage": {
        "total_input_tokens": getattr(usage, "prompt_tokens", None),
        "total_output_tokens": getattr(usage, "completion_tokens", None)}}


def _ask(model, payload, on_text=None):
    """Gemini answers in one piece; only Sarvam reports its text while writing."""
    if not model.startswith("gemini-"):
        return _ask_sarvam(model, payload, on_text=on_text)
    limit = payload["generation_config"]["max_output_tokens"]
    return gemini.request_interaction(
        {**{key: value for key, value in payload.items() if key not in {"must_use_a_tool", "answer_now"}}, "model": model, "generation_config": gemini.generation_config(model, limit)},
        timeout=config.GEMINI_TIMEOUT_SECONDS)


class Chain:
    """The models for one turn. Whoever answers first keeps the turn, because tool calls carry
    private signatures that another model would reject."""

    def __init__(self):
        self._start = 0

    def request(self, payload, on_text=None):
        """One model round. Raises GeminiError only when no model in the chain could answer."""
        kind = "busy"
        heard = []

        def hear(model, text):
            heard.append(model)
            on_text(model, text)

        models = list(enumerate(config.LLM_CHAIN))[self._start:]
        # If everything is paused, trying again is still better than not answering.
        all_paused = not any(breaker.allows(model) for _, model in models)
        for index, model in models:
            if not all_paused and not breaker.allows(model):
                continue
            started = time.perf_counter()
            try:
                result = _ask(model, payload, hear if on_text else None)
            except live.TurnCancelled:
                raise
            except paid.PaidCallError as exc:  # Our own decision, so it says nothing about the provider's health.
                raise gemini.GeminiError(0, exc.reason, category=f"chain_{exc.kind}") from None
            except Exception as exc:
                breaker.record(model, ok=False)
                kind, status, reason = failures.classify(exc)
                LOG.warning("Model %s failed in %s ms cause=%s http=%s reason=%s", model,
                            round((time.perf_counter() - started) * 1000), failures.cause(exc), status, reason)
                if heard:
                    break  # Part of the answer may have been spoken, so nobody else can start it again.
                continue
            breaker.record(model, ok=True)
            LOG.info("Model %s answered in %s ms", model, round((time.perf_counter() - started) * 1000))
            self._start = index
            return {**result, "model": model}
        LOG.error("No model in LLM_CHAIN could answer.")
        # Status 0 so that the agent does not retry a chain that has already been tried.
        raise gemini.GeminiError(0, "Every configured model failed.", category=f"chain_{kind}")
