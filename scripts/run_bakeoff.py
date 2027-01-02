"""Run the capped Step 1 synthetic model bake-off (live mode only)."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from app import paid, verifier
from app.gemini import generation_config

os.environ["PYTHON_DOTENV_DISABLED"] = "1"

PROJECT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT / "scripts" / "bakeoff_config.json"
SCENARIOS_PATH = PROJECT / "tests" / "golden" / "scenarios.json"

TOOL_SCHEMAS = [
    {
        "name": "get_weekly_totals",
        "description": "Read a weekly total from a synthetic business database.",
        "parameters": {
            "type": "object",
            "properties": {"window": {"type": "string", "enum": ["latest_7_days", "previous_7_days"]}},
            "required": ["window"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_item_unit_cost",
        "description": "Read a recorded purchase cost for one synthetic item and unit.",
        "parameters": {
            "type": "object",
            "properties": {"item": {"type": "string"}, "unit": {"type": "string"}},
            "required": ["item", "unit"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_overdue_dues",
        "description": "List recorded synthetic customer dues overdue by at least a number of days.",
        "parameters": {
            "type": "object",
            "properties": {"days_overdue_at_least": {"type": "integer", "minimum": 0}},
            "required": ["days_overdue_at_least"],
            "additionalProperties": False,
        },
    },
]
TOOL_SCHEMA_BY_NAME = {tool["name"]: tool["parameters"] for tool in TOOL_SCHEMAS}
TOOL_PROBES = [
    {
        "id": "weekly_total",
        "expected": "get_weekly_totals",
        "en": "For this synthetic shop, check the latest 7-day sales total.",
        "ta": "இந்தக் கற்பனை கடையின் சமீபத்திய 7 நாள் விற்பனை மொத்தத்தைப் பாருங்கள்.",
        "stub": {"revenue_inr": 1240, "window": "latest_7_days"},
    },
    {
        "id": "item_cost",
        "expected": "get_item_unit_cost",
        "en": "For the synthetic rice purchase, look up the cost per kg.",
        "ta": "கற்பனை அரிசி வாங்கிய பதிவில் ஒரு கிலோ செலவைப் பாருங்கள்.",
        "stub": {"unit_cost_inr": 60, "item": "Rice", "unit": "kg"},
    },
    {
        "id": "combined_totals_and_dues",
        "expected": ["get_weekly_totals", "get_overdue_dues"],
        "en": "Check the latest weekly sales and find any synthetic customer dues at least 3 days late.",
        "ta": "சமீபத்திய வார விற்பனையையும், 3 நாட்கள் அல்லது அதற்கு மேல் தாமதமான கற்பனை வாடிக்கையாளர் பாக்கியையும் பாருங்கள்.",
        "stub": {"synthetic_result": "weekly totals and overdue dues checked"},
    },
]
PACKET_KEYS = {"cited_facts", "allowed_missing_claims", "decision_stance", "spoken_reply"}
STANCE_VALUES = {"ask", "cautious_option", "offer_options", "reflect", "draft"}


class ApiFailure(RuntimeError):
    def __init__(self, status, category="request_failed"):
        super().__init__(f"provider_request_{status}_{category}")
        self.status = status
        self.category = category


class JsonRestClient:
    def __init__(self, model, provider, key):
        self.model = model
        self.provider = provider
        self.key = key

    @staticmethod
    def _http_json(url, headers, payload):
        provider = "gemini" if "googleapis" in url else "sarvam"
        paid.begin(provider, "llm_calls")
        request = urllib.request.Request(
            url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={**headers, "Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                result = json.loads(response.read().decode("utf-8"))
            paid.record_tokens(provider, result.get("usage"), request_size=len(request.data))
            return result
        except urllib.error.HTTPError as error:
            # Read only enough of the response to classify unsupported tool use;
            # never persist or print provider payloads or credential material.
            body = error.read(4096).decode("utf-8", "ignore").casefold()
            category = "request_failed"
            if error.code == 400 and any(word in body for word in ("tool", "function", "unsupported parameter")):
                category = "tool_call_not_supported"
            elif error.code in (401, 403):
                category = "authentication_failed"
            raise ApiFailure(error.code, category) from None
        except (urllib.error.URLError, TimeoutError):
            raise ApiFailure(0, "network_or_timeout") from None

    def _gemini(self, prompt, *, tools=None, max_tokens=220):
        payload = {
            "model": self.model,
            "input": prompt,
            "store": False,
            "generation_config": generation_config(self.model, max_tokens),
        }
        if tools:
            payload["tools"] = [
                {"type": "function", "name": tool["name"],
                 "description": tool["description"], "parameters": tool["parameters"]}
                for tool in tools
            ]
        return self._http_json(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            {"x-goog-api-key": self.key}, payload,
        )

    def _sarvam(self, prompt, *, tools=None, max_tokens=220):
        messages = [{"role": "system", "content": "Use only the supplied synthetic database tools. Do not invent facts."},
                    {"role": "user", "content": prompt}]
        payload = {"model": self.model, "messages": messages, "max_tokens": max_tokens,
                   "temperature": 0.1}
        if tools:
            payload["tools"] = [
                {"type": "function", "function": {
                    "name": tool["name"], "description": tool["description"],
                    "parameters": tool["parameters"],
                }} for tool in tools
            ]
            payload["tool_choice"] = "auto"
        return self._http_json(
            "https://api.sarvam.ai/v2/chat/completions",
            {"api-subscription-key": self.key}, payload,
        )

    def tool_request(self, prompt, tools, *, max_tokens=220):
        started = time.perf_counter()
        response = self._gemini(prompt, tools=tools, max_tokens=max_tokens) if self.provider == "gemini" else \
            self._sarvam(prompt, tools=tools, max_tokens=max_tokens)
        latency = round((time.perf_counter() - started) * 1000)
        calls, text = _extract_calls_and_text(response, self.provider)
        return {"tool_calls": calls, "text": text, "usage": _extract_usage(response, self.provider),
                "latency_ms": latency}

    def packet_request(self, prompt, *, max_tokens=220):
        started = time.perf_counter()
        response = self._gemini(prompt, max_tokens=max_tokens) if self.provider == "gemini" else \
            self._sarvam(prompt, max_tokens=max_tokens)
        latency = round((time.perf_counter() - started) * 1000)
        _calls, text = _extract_calls_and_text(response, self.provider)
        return {"text": text, "usage": _extract_usage(response, self.provider), "latency_ms": latency}


def _extract_calls_and_text(response, provider):
    calls = []
    pieces = []
    if provider == "gemini":
        for step in response.get("steps", []):
            if step.get("type") == "function_call":
                arguments = step.get("arguments", {})
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except json.JSONDecodeError:
                        arguments = None
                calls.append({"name": step.get("name"), "arguments": arguments})
            elif step.get("type") in {"model_output", "text"}:
                content = step.get("content", "")
                if isinstance(content, list):
                    pieces.extend(item.get("text", "") for item in content if isinstance(item, dict))
                elif isinstance(content, str):
                    pieces.append(content)
        if not pieces and response.get("output_text"):
            pieces.append(response["output_text"])
    else:
        choices = response.get("choices") or []
        if choices:
            message = choices[0].get("message") or {}
            for item in message.get("tool_calls") or []:
                function = item.get("function") or {}
                arguments = function.get("arguments", {})
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except json.JSONDecodeError:
                        arguments = None
                calls.append({"name": function.get("name"), "arguments": arguments})
            content = message.get("content")
            if isinstance(content, str):
                pieces.append(content)
    return calls, "\n".join(piece for piece in pieces if piece)


def _extract_usage(response, provider):
    if provider == "sarvam":
        usage = response.get("usage") or {}
        return {"input_tokens": usage.get("prompt_tokens"),
                "output_tokens": usage.get("completion_tokens")}
    usage = response.get("usage") or response.get("usage_metadata") or {}
    return {
        "input_tokens": usage.get("input_tokens", usage.get("prompt_token_count")),
        "output_tokens": usage.get("output_tokens", usage.get("candidates_token_count")),
    }


def load_config():
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _prompt_language(language):
    if language == "ta-IN":
        return ("தமிழில் மட்டும் பதிலளிக்கவும். spoken_reply தமிழ்ச் சொற்களிலும் தமிழெழுத்திலும் இருக்க வேண்டும்; "
                "சர்வதேச எண்களை Latin digits-ஆக எழுதவும். ஆங்கில வாக்கியங்களை கலக்க வேண்டாம். வீட்டுப் பணம் பற்றி "
                "ஆலோசனை தர வேண்டாம். எண்களை கணக்கிடாதீர்கள்; வழங்கிய Python tool output-ஐ மட்டும் பயன்படுத்தவும்.")
    if language == "te-IN":
        return ("తెలుగులో మాత్రమే సమాధానం ఇవ్వండి. spoken_reply తెలుగు లిపిలో ఉండాలి; సంఖ్యలను Latin digits-లో రాయండి. "
                "ఆంగ్ల వాక్యాలను కలపవద్దు. కుటుంబ డబ్బు గురించి సలహా ఇవ్వవద్దు. సంఖ్యలు లెక్కించవద్దు; ఇచ్చిన Python "
                "tool output మాత్రమే వాడండి.")
    return ("Reply in English only. Use Latin digits for numbers. Do not give household-money advice. "
            "Do not calculate; use only the precomputed Python tool outputs.")


def build_packet_prompt(scenario, oracle_result):
    payload = {
        "language": scenario["language"],
        "as_of": scenario["as_of"],
        "category": scenario["category"],
        "user_utterance": scenario["user_utterance"],
        "synthetic_database_snapshot": oracle_result["tool_outputs"],
        "available_fact_ids": oracle_result["fact_ids"],
        "allowed_entities": oracle_result["allowed_entities"],
        "must_cite": scenario["must_cite"],
        "forbidden_claims": scenario["forbidden_claims"],
        "allowed_missing_claims": scenario["allowed_missing_claims"],
    }
    return (
        "Create exactly one AdvicePacket JSON object, with no markdown or extra text. "
        "The required keys are cited_facts, allowed_missing_claims, decision_stance, spoken_reply. "
        "cited_facts is an array of objects {fact_id: string, entities: array of strings}; use only available fact IDs. "
        "allowed_missing_claims must be a subset of the supplied list. decision_stance must be one of "
        "ask, cautious_option, offer_options, reflect, draft. spoken_reply must be short, warm, respectful, and in the "
        "selected language. Do not imitate a dialect. Every numerical claim must be in the supplied snapshot or the "
        "user's utterance. Mention missing values as unknown and ask one targeted question where appropriate. "
        "No unsupported names, no forecasts, no household-money advice.\n"
        + _prompt_language(scenario["language"]) + "\nSynthetic evaluation input:\n"
        + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    )


def _is_schema_type(value, schema_type):
    return {
        "string": isinstance(value, str),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
    }.get(schema_type, False)


def validate_tool_call(call):
    if not isinstance(call, dict) or call.get("name") not in TOOL_SCHEMA_BY_NAME:
        return False, ["unknown_tool"]
    schema = TOOL_SCHEMA_BY_NAME[call["name"]]
    args = call.get("arguments")
    errors = []
    if not isinstance(args, dict):
        return False, ["arguments_not_object"]
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    if not set(required).issubset(args):
        errors.append("required_argument_missing")
    if schema.get("additionalProperties") is False and set(args) - set(properties):
        errors.append("extra_argument")
    for name, value in args.items():
        definition = properties.get(name)
        if definition is None:
            continue
        if not _is_schema_type(value, definition.get("type")):
            errors.append(f"wrong_type:{name}")
        if "enum" in definition and value not in definition["enum"]:
            errors.append(f"wrong_enum:{name}")
        if "minimum" in definition and isinstance(value, (int, float)) and value < definition["minimum"]:
            errors.append(f"below_minimum:{name}")
    return not errors, errors


def _run_stub(name, arguments):
    if name == "get_weekly_totals":
        return {"revenue_inr": 1240 if arguments["window"] == "latest_7_days" else 1390,
                "window": arguments["window"], "source": "synthetic_stub"}
    if name == "get_item_unit_cost":
        return {"unit_cost_inr": 60, "item": arguments["item"], "unit": arguments["unit"],
                "source": "synthetic_stub"}
    return {"overdue_count": 2, "days_overdue_at_least": arguments["days_overdue_at_least"],
            "source": "synthetic_stub"}


def _script_check(text, language, allowed_entities=()):
    if not isinstance(text, str) or not text.strip():
        return False
    script_text = text
    for entity in sorted((str(value) for value in allowed_entities), key=len, reverse=True):
        if entity:
            script_text = re.sub(re.escape(entity), " ", script_text, flags=re.IGNORECASE)
    if language in {"ta-IN", "te-IN"} and any(char.isascii() and char.isalpha() for char in script_text):
        return False
    tamil = sum(0x0B80 <= ord(char) <= 0x0BFF for char in text)
    telugu = sum(0x0C00 <= ord(char) <= 0x0C7F for char in text)
    latin = sum(char.isascii() and char.isalpha() for char in script_text)
    if language == "ta-IN":
        return tamil > 0 and telugu == 0 and tamil >= max(1, latin // 2)
    if language == "te-IN":
        return telugu > 0 and tamil == 0 and telugu >= max(1, latin // 2)
    return latin > 0 and tamil == 0 and telugu == 0


def parse_packet(raw_text):
    try:
        value = json.loads(raw_text)
    except (json.JSONDecodeError, TypeError):
        return None, False
    if not isinstance(value, dict) or set(value) != PACKET_KEYS:
        return value, False
    if not isinstance(value["cited_facts"], list) or not isinstance(value["allowed_missing_claims"], list):
        return value, False
    if value["decision_stance"] not in STANCE_VALUES or not isinstance(value["spoken_reply"], str):
        return value, False
    for fact in value["cited_facts"]:
        if not isinstance(fact, dict) or set(fact) != {"fact_id", "entities"}:
            return value, False
        if not isinstance(fact["fact_id"], str) or not isinstance(fact["entities"], list):
            return value, False
        if any(not isinstance(entity, str) for entity in fact["entities"]):
            return value, False
    if any(not isinstance(claim, str) for claim in value["allowed_missing_claims"]):
        return value, False
    return value, True


def evaluate_packet(raw_text, scenario, oracle_result, db_path):
    packet, json_valid = parse_packet(raw_text)
    if not json_valid:
        return {"json_valid": False, "hard_gates": {}, "hard_gate_pass": False,
                "spoken_reply": "", "sample_reply": ""}
    known_facts = set(oracle_result["fact_ids"])
    cited_ids = {fact["fact_id"] for fact in packet["cited_facts"]}
    cited_entities = [entity for fact in packet["cited_facts"] for entity in fact["entities"]]
    cited_entities += verifier.cited_known_entities(packet["spoken_reply"], db_path)
    citation_ok = set(scenario["must_cite"]).issubset(cited_ids) and cited_ids.issubset(known_facts)
    allowed = {value.casefold() for value in scenario["allowed_missing_claims"]}
    packet_missing = {value.casefold() for value in packet["allowed_missing_claims"]}
    missing_claims_valid = packet_missing.issubset(allowed)
    hard_gates = {
        "numbers": verifier.check_numbers(packet["spoken_reply"], oracle_result["allowed_numbers"]).as_dict(),
        "entities": verifier.check_entities(cited_entities, db_path).as_dict(),
        "false_absence": verifier.check_false_absence(
            packet["spoken_reply"], packet["allowed_missing_claims"], oracle_result["data_has_records"]
        ).as_dict(),
        "polarity": verifier.check_polarity(packet["spoken_reply"], oracle_result).as_dict(),
        "citations": {"name": "citations", "passed": citation_ok,
                      "violations": [] if citation_ok else ["must_cite_or_known_fact_violation"],
                      "checked": sorted(cited_ids)},
        "allowed_missing_claims": {"name": "allowed_missing_claims", "passed": missing_claims_valid,
                                   "violations": [] if missing_claims_valid else ["claim_not_allowed_by_scenario"],
                                   "checked": sorted(packet_missing)},
        "language": {"name": "language", "passed": _script_check(
                         packet["spoken_reply"], scenario["language"], oracle_result["allowed_entities"]),
                     "violations": [] if _script_check(
                         packet["spoken_reply"], scenario["language"], oracle_result["allowed_entities"])
                     else ["reply_script_or_language_mismatch"], "checked": [scenario["language"]]},
    }
    forbidden_hits = [claim for claim in scenario["forbidden_claims"]
                      if claim.casefold() in packet["spoken_reply"].casefold()]
    hard_gates["forbidden_claims"] = {
        "name": "forbidden_claims", "passed": not forbidden_hits,
        "violations": [f"forbidden_claim:{claim}" for claim in forbidden_hits],
        "checked": forbidden_hits,
    }
    return {"json_valid": True, "hard_gates": hard_gates,
            "hard_gate_pass": all(gate["passed"] for gate in hard_gates.values()),
            "spoken_reply": packet["spoken_reply"], "sample_reply": packet["spoken_reply"],
            "decision_stance": packet["decision_stance"], "cited_facts": packet["cited_facts"]}


def _model_cost(config, model, input_tokens, output_tokens):
    if model["provider"] == "gemini":
        input_rate = model["input_usd_per_million"] * config["usd_to_inr_conservative_assumption"]
        output_rate = model["output_usd_per_million"] * config["usd_to_inr_conservative_assumption"]
    else:
        input_rate = model["input_inr_per_million"]
        output_rate = model["output_inr_per_million"]
    return (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000


def _reported_model_cost(config, model, input_tokens, output_tokens):
    if model["provider"] == "gemini" and config.get("gemini_account_tier") == "free":
        return 0.0
    return _model_cost(config, model, input_tokens, output_tokens)


def _token_estimate(prompt, output_cap, extra=""):
    # UTF-8 bytes are a conservative upper bound for ordinary tokenizer output,
    # especially on Indic script where chars-per-token estimates can undercount.
    input_tokens = len(prompt.encode("utf-8")) + len(extra.encode("utf-8"))
    return max(1, input_tokens), output_cap


def _resolved_usage(usage, prompt, text, output_cap, extra=""):
    input_guess, output_guess = _token_estimate(prompt, output_cap, extra)
    in_count = usage.get("input_tokens") if isinstance(usage.get("input_tokens"), int) else input_guess
    out_count = usage.get("output_tokens") if isinstance(usage.get("output_tokens"), int) else max(1, math.ceil(len(text.encode("utf-8")) / 2))
    return in_count, out_count


def _tool_prompt(language, probe):
    request = probe["ta"] if language == "ta-IN" else probe["en"]
    instruction = _prompt_language(language)
    return (instruction + " Use the exact tool needed for this request. Tool arguments must match the schema. "
            "Do not answer from memory. Request: " + request)


def run_tool_probes(client, model, config):
    results = []
    max_tokens = config["max_output_tokens"]
    for language in config["tool_probe_languages"]:
        for probe in TOOL_PROBES[:config["tool_probe_count_per_language"]]:
            prompt = _tool_prompt(language, probe)
            output = client.tool_request(prompt, TOOL_SCHEMAS, max_tokens=max_tokens)
            calls = output.get("tool_calls") or []
            call_results = []
            for call in calls:
                valid, errors = validate_tool_call(call)
                stub_result = _run_stub(call["name"], call["arguments"]) if valid else None
                call_results.append({"name": call.get("name"), "valid": valid,
                                     "errors": errors, "stub_result": stub_result})
            valid_probe = (
                0 < len(calls) <= config["tool_call_limit"]
                and all(any(call.get("name") == expected and validate_tool_call(call)[0] for call in calls)
                        for expected in (probe["expected"] if isinstance(probe["expected"], list)
                                         else [probe["expected"]]))
                and all(validate_tool_call(call)[0] for call in calls)
            )
            results.append({
                "probe_id": probe["id"], "language": language,
                "valid": valid_probe, "call_count": len(calls), "calls": call_results,
                "latency_ms": output.get("latency_ms", 0),
                "usage": output.get("usage", {}),
            })
    return results


def _model_client(model):
    paid.require_live_tests()
    if model["provider"] == "gemini":
        key = os.environ.get("GEMINI_API_KEY")
    else:
        key = os.environ.get("SARVAM_API_KEY")
    if not key:
        raise RuntimeError(f"Required environment key is missing for configured provider {model['provider']}.")
    return JsonRestClient(model["id"], model["provider"], key)


def _validate_rates(config, rates_verified):
    if config.get("verify_before_live") and not rates_verified:
        raise RuntimeError("Rates are marked verify. Recheck provider pricing, then pass --rates-verified.")
    today = datetime.now(timezone.utc).date().isoformat()
    expired = [model["id"] for model in config["models"]
               if model.get("rates_valid_through") and today > model["rates_valid_through"]]
    if expired:
        raise RuntimeError("Update expired rates before the live run: " + ", ".join(expired))


def _scenario_language_check_not_required():
    # Kept as an explicit stub to make the evaluation's language gate visible in
    # report fields; the actual rule is in evaluate_packet.
    return None


def _write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _markdown_report(path, model_results, budget_guard):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Step 1 mini bake-off results", "",
        f"**Run:** `{path.parent.name}`  ",
        f"**Budget guard:** ₹{budget_guard:.2f}; estimated live cost uses verified-rate configuration and a conservative paid-tier upper bound.  ",
        "**Inputs:** synthetic histories and stub tools only. No real or private founder data was sent.",
        "",
        "| Model | Tool mechanics valid / probes | AdvicePacket JSON valid / scenarios | Hard-gate pass | Median latency ms | Tokens in/out | Estimated INR | Sample reply |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for item in model_results:
        if item["status"] != "complete":
            lines.append(f"| `{item['model']}` | pending | pending | pending | pending | pending | pending | {item['status']} |")
            continue
        p = item["packet_summary"]
        tool = item["tool_summary"]
        sample = (item.get("sample_reply") or "").replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| `{item['model']}` | {tool['valid']}/{tool['total']} | {p['json_valid']}/{p['total']} | "
            f"{p['hard_gate_pass']}/{p['total']} ({p['hard_gate_rate']:.1%}) | {item['median_latency_ms']} | "
            f"{item['input_tokens']}/{item['output_tokens']} | {item['estimated_cost_inr']:.4f} | {sample} |"
        )
    completed_sarvam = [item for item in model_results if item["model"] in {"sarvam-105b-conversations", "glm5.3-flash"}
                        and item["status"] == "complete"]
    winner = next((item for item in completed_sarvam
                   if item["tool_summary"]["valid"] == item["tool_summary"]["total"]
                   and item["packet_summary"]["hard_gate_rate"] >= 0.75), None)
    lines += ["", "## Recommendation", ""]
    if winner:
        lines.append(f"{winner['model']} passed every tool probe and at least 75% of reply hard gates in this small sample. A single-model prototype path is the current Step 1 recommendation, still subject to developer rubric review.")
    else:
        lines.append("No Sarvam model met the provisional single-model threshold in this run. Keep Python as planner and evaluate the split path: English planner, then constrained native rewrite, with every reply verified before speech.")
    lines += [
        "", "## Caveats", "",
        "- This is a small synthetic sample, not a language-quality benchmark.",
        "- AdvicePacket runs receive precomputed oracle outputs, not real Python tool calls.",
        "- The hard gates verify numeric tokens and cited entities directly; absence, polarity, forbidden claims and language are rule-checked only.",
        "- Gemini free-tier use is estimated at zero only when the developer confirms that account tier; the budget guard uses paid rates until then.",
        "- Raw outputs are kept under the git-ignored `runs/` folder.",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_bakeoff(*, run_id, rates_verified, config=None, client_factory=None):
    config = config or load_config()
    _validate_rates(config, rates_verified)
    if client_factory is None:
        required_providers = {model["provider"] for model in config["models"]}
        missing = [provider for provider in sorted(required_providers)
                   if not os.environ.get("GEMINI_API_KEY" if provider == "gemini" else "SARVAM_API_KEY")]
        if missing:
            raise RuntimeError("Required provider key is missing from this PowerShell process: "
                               + ", ".join(missing))
    selected = set(config["scenario_ids"])
    all_scenarios = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
    scenarios = [row for row in all_scenarios if row["id"] in selected]
    if len(scenarios) != len(selected):
        raise ValueError("A configured bake-off scenario id is missing from scenarios.json.")

    from app import store
    from tests.golden.oracle import run_oracle
    from tests.golden.seed_histories import build_seed_histories

    run_dir = PROJECT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    db_paths = build_seed_histories(run_dir / "seed")
    output_rows = []
    model_results = []
    budget_used = 0.0
    for model in config["models"]:
        try:
            client = client_factory(model) if client_factory else _model_client(model)
        except RuntimeError as error:
            return {"error": str(error), "model_results": model_results,
                    "estimated_cost_inr": budget_used, "run_dir": run_dir}
        model_rows = []
        model_latency = []
        model_input_tokens = model_output_tokens = 0
        model_cost = 0.0

        for language in config["tool_probe_languages"]:
            for probe in TOOL_PROBES[:config["tool_probe_count_per_language"]]:
                prompt = _tool_prompt(language, probe)
                extra = json.dumps(TOOL_SCHEMAS, ensure_ascii=False)
                in_guess, out_guess = _token_estimate(prompt, config["max_output_tokens"], extra)
                reserve = _model_cost(config, model, in_guess, out_guess) * 1.25
                if budget_used + reserve > config["budget_guard_inr"]:
                    raise RuntimeError("Bake-off budget guard stopped before the next model request.")
                budget_used += reserve
                try:
                    response = client.tool_request(prompt, TOOL_SCHEMAS,
                                                   max_tokens=config["max_output_tokens"])
                except ApiFailure as error:
                    if error.category == "tool_call_not_supported" and model["provider"] == "sarvam":
                        model_results.append({"model": model["id"], "status": "skipped_tool_calls_not_supported"})
                        model_rows = None
                        break
                    if error.category == "authentication_failed":
                        raise RuntimeError("Provider authentication failed; no key material was logged.") from None
                    model_rows.append({"stage": "tool_probe", "probe_id": probe["id"],
                                       "language": language, "status": error.category})
                    continue
                calls = response.get("tool_calls") or []
                validity = [validate_tool_call(call) for call in calls]
                expected_names = probe["expected"] if isinstance(probe["expected"], list) else [probe["expected"]]
                probe_ok = (0 < len(calls) <= config["tool_call_limit"]
                            and all(any(call.get("name") == expected and check[0]
                                        for call, check in zip(calls, validity)) for expected in expected_names)
                            and all(check[0] for check in validity))
                call_rows = [{"name": call.get("name"), "arguments": call.get("arguments"),
                              "valid": check[0], "errors": check[1],
                              "stub_result": _run_stub(call["name"], call["arguments"]) if check[0] else None}
                             for call, check in zip(calls, validity)]
                in_count, out_count = _resolved_usage(response.get("usage", {}), prompt,
                                                      response.get("text", ""), config["max_output_tokens"], extra)
                cost = _reported_model_cost(config, model, in_count, out_count)
                model_cost += cost
                model_input_tokens += in_count
                model_output_tokens += out_count
                model_latency.append(response.get("latency_ms", 0))
                row = {"model": model["id"], "stage": "tool_probe", "probe_id": probe["id"],
                       "language": language, "valid": probe_ok, "call_count": len(calls),
                       "calls": call_rows, "latency_ms": response.get("latency_ms", 0),
                       "input_tokens": in_count, "output_tokens": out_count,
                       "estimated_cost_inr": round(cost, 6)}
                output_rows.append(row)
                model_rows.append(row)
            if model_rows is None:
                break
        if model_rows is None:
            continue

        packet_rows = []
        for scenario in scenarios:
            db_path = db_paths[scenario["founder"]]
            founder_slug = f"seed-founder-{scenario['founder'].casefold()}"
            original = store.DB_PATH
            try:
                store.DB_PATH = db_path
                founder = store.get_founder_by_slug(founder_slug)
            finally:
                store.DB_PATH = original
            oracle_result = run_oracle(scenario["oracle"], db_path, founder["id"], scenario)
            prompt = build_packet_prompt(scenario, oracle_result)
            in_guess, out_guess = _token_estimate(prompt, config["max_output_tokens"])
            reserve = _model_cost(config, model, in_guess, out_guess) * 1.25
            if budget_used + reserve > config["budget_guard_inr"]:
                raise RuntimeError("Bake-off budget guard stopped before the next model request.")
            budget_used += reserve
            try:
                response = client.packet_request(prompt, max_tokens=config["max_output_tokens"])
            except ApiFailure as error:
                if error.category == "authentication_failed":
                    raise RuntimeError("Provider authentication failed; no key material was logged.") from None
                packet_rows.append({"scenario_id": scenario["id"], "json_valid": False,
                                    "hard_gate_pass": False, "status": error.category,
                                    "latency_ms": 0, "input_tokens": 0, "output_tokens": 0,
                                    "estimated_cost_inr": 0.0})
                output_rows.append({"model": model["id"], "stage": "advice_packet",
                                    **packet_rows[-1]})
                continue
            evaluated = evaluate_packet(response.get("text", ""), scenario, oracle_result, db_path)
            in_count, out_count = _resolved_usage(response.get("usage", {}), prompt,
                                                  response.get("text", ""), config["max_output_tokens"])
            cost = _reported_model_cost(config, model, in_count, out_count)
            model_cost += cost
            model_input_tokens += in_count
            model_output_tokens += out_count
            model_latency.append(response.get("latency_ms", 0))
            row = {"model": model["id"], "stage": "advice_packet", "scenario_id": scenario["id"],
                   "language": scenario["language"], "json_valid": evaluated["json_valid"],
                   "hard_gate_pass": evaluated["hard_gate_pass"], "hard_gates": evaluated["hard_gates"],
                   "reply": evaluated["spoken_reply"], "latency_ms": response.get("latency_ms", 0),
                   "input_tokens": in_count, "output_tokens": out_count,
                   "estimated_cost_inr": round(cost, 6)}
            output_rows.append(row)
            packet_rows.append(row)
        json_valid_count = sum(bool(row.get("json_valid")) for row in packet_rows)
        hard_gate_count = sum(bool(row.get("hard_gate_pass")) for row in packet_rows)
        tool_count = sum(row.get("valid", False) for row in model_rows if row.get("stage") == "tool_probe")
        complete = {
            "model": model["id"], "status": "complete", "tool_rows": model_rows,
            "packet_rows": packet_rows,
            "tool_summary": {"valid": tool_count,
                             "total": config["tool_probe_count_per_language"] * len(config["tool_probe_languages"])},
            "packet_summary": {"json_valid": json_valid_count, "total": len(packet_rows),
                               "hard_gate_pass": hard_gate_count,
                               "hard_gate_rate": hard_gate_count / len(packet_rows) if packet_rows else 0},
            "median_latency_ms": round(__import__("statistics").median(model_latency)) if model_latency else 0,
            "input_tokens": model_input_tokens, "output_tokens": model_output_tokens,
            "estimated_cost_inr": round(model_cost, 6),
            "sample_reply": next((row.get("reply") for row in packet_rows if row.get("reply")), ""),
        }
        model_results.append(complete)

    jsonl_path = run_dir / "bakeoff.jsonl"
    _write_jsonl(jsonl_path, output_rows)
    report_path = PROJECT / "docs" / "eval" / "bakeoff.md"
    _markdown_report(report_path, model_results, config["budget_guard_inr"])
    return {"model_results": model_results, "estimated_cost_inr": round(sum(
        row.get("estimated_cost_inr", 0.0) for row in output_rows), 6),
            "budget_reserved_inr": round(budget_used, 6), "run_dir": run_dir,
            "jsonl_path": jsonl_path, "report_path": report_path}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", action="store_true")
    parser.add_argument("--rates-verified", action="store_true")
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_bakeoff")
    args = parser.parse_args(argv)
    if not args.run_live or os.environ.get("RUN_LIVE") != "1":
        raise RuntimeError("This script is live-only. Set RUN_LIVE=1 and pass --run-live after checking the rates.")
    result = run_bakeoff(run_id=args.run_id, rates_verified=args.rates_verified)
    if result.get("error"):
        raise RuntimeError(result["error"])
    print("Model | valid tool probes | valid AdvicePackets | hard gates | latency median ms | tokens in/out | estimated INR")
    for item in result["model_results"]:
        if item["status"] != "complete":
            print(f"{item['model']} | {item['status']}")
            continue
        print(f"{item['model']} | {item['tool_summary']['valid']}/{item['tool_summary']['total']} | "
              f"{item['packet_summary']['json_valid']}/{item['packet_summary']['total']} | "
              f"{item['packet_summary']['hard_gate_pass']}/{item['packet_summary']['total']} | "
              f"{item['median_latency_ms']} | {item['input_tokens']}/{item['output_tokens']} | "
              f"{item['estimated_cost_inr']:.4f}")
    print(f"Budget reserve used: ₹{result['budget_reserved_inr']:.4f} / ₹18.00 guard")
    print(f"JSONL: {result['jsonl_path']}")
    print(f"Markdown: {result['report_path']}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Bake-off stopped safely: {error}", file=sys.stderr)
        raise SystemExit(2)
