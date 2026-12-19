import json
import os
from math import ceil, isfinite

from sarvamai import SarvamAI

num = {"type": ["number", "null"]}
txt = {"type": ["string", "null"]}
schema = {
    "type": "object",
    "properties": {
        "sold": {"type": "array", "items": {
            "type": "object",
            "properties": {"item": {"type": "string"}, "quantity": num, "unit_price": num},
            "required": ["item", "quantity", "unit_price"],
            "additionalProperties": False}},
        "spent": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "item": {"type": "string"}, "quantity": num, "unit": txt, "amount": num,
            },
            "required": ["item", "quantity", "unit", "amount"],
            "additionalProperties": False}},
        "owed_to_me": {"type": "array", "items": {
            "type": "object",
            "properties": {"person": {"type": "string"}, "amount": num},
            "required": ["person", "amount"],
            "additionalProperties": False}},
        "dues_paid": {"type": "array", "items": {
            "type": "object",
            "properties": {"person": {"type": "string"}, "amount": num},
            "required": ["person", "amount"],
            "additionalProperties": False}},
    },
    "required": ["sold", "spent", "owed_to_me", "dues_paid"],
    "additionalProperties": False,
}

system = (
    "You extract a small shop owner's daily business facts from a spoken transcript "
    "(Tamil, Telugu, English, or mixed across these languages). Amounts are in rupees. "
    "Extract ONLY what was said. Convert spoken number words to digits in all three languages, "
    "including Tamil nooru (100), irunooru (200), aayiram (1000); Telugu vanda (100), "
    "rendu vandalu (200), veyyi (1000); and English hundred and thousand. "
    "If a number was not stated, use null. Never guess or calculate totals. "
    "For sold items, unit_price is the stated price per unit. For spent items, "
    "quantity and unit describe the purchase and amount is the total paid. "
    "Use null for an unstated purchase quantity or unit. Record money received against a prior debt "
    "as dues_paid with the payer's person name and the amount; do not subtract it from an older entry. "
    "Write item and person names in English letters."
)

class ExtractionError(ValueError):
    """The service could not return usable business facts."""


def _validate(value, definition):
    types = definition["type"]
    types = types if isinstance(types, list) else [types]
    matches = {
        "null": value is None,
        "string": isinstance(value, str),
        "number": (isinstance(value, (int, float)) and not isinstance(value, bool)
                   and (not isinstance(value, float) or isfinite(value))),
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
    }
    if not any(matches[kind] for kind in types):
        raise ValueError("Unexpected value type.")
    if isinstance(value, dict):
        properties = definition["properties"]
        if not set(definition.get("required", ())).issubset(value):
            raise ValueError("Missing required fields.")
        if not definition.get("additionalProperties", True) and set(value) - set(properties):
            raise ValueError("Unexpected fields.")
        for key, child in value.items():
            if key in properties:
                _validate(child, properties[key])
    elif isinstance(value, list):
        for child in value:
            _validate(child, definition["items"])


def validate_facts(facts):
    """Validate a daily record against the same schema sent to the service."""
    _validate(facts, schema)
    return facts


def _usage_value(usage, name):
    if isinstance(usage, dict):
        return usage.get(name)
    return getattr(usage, name, None)


def extract_with_usage(transcript: str, *, client=None):
    """Extract validated facts and the model token usage for cost reporting."""
    if client is None:
        client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
    input_tokens = output_tokens = 0
    for attempt in range(2):
        instruction = system
        if attempt:
            instruction += " Return a JSON object matching the requested schema exactly."
        response = client.chat.completions(
            model="sarvam-105b",
            messages=[
                {"role": "system", "content": instruction},
                {"role": "user", "content": transcript},
            ],
            reasoning_effort=None,
            request_options={
                "max_retries": 0,
                "timeout_in_seconds": 45,
                "additional_body_parameters": {
                    "response_format": {"type": "json_schema", "json_schema": {
                        "name": "daily_record", "strict": True, "schema": schema}}
                },
            },
        )
        usage = getattr(response, "usage", None)
        input_count = _usage_value(usage, "prompt_tokens")
        output_count = _usage_value(usage, "completion_tokens")
        input_tokens += input_count if isinstance(input_count, int) else ceil(
            (len(system) + len(transcript) + len(json.dumps(schema, ensure_ascii=False))) / 4
        )
        content = None
        try:
            content = response.choices[0].message.content
            output_tokens += output_count if isinstance(output_count, int) else ceil(len(content or "") / 4)
            facts = validate_facts(json.loads(content))
            return facts, {"input_tokens": input_tokens, "output_tokens": output_tokens}
        except (ValueError, TypeError, IndexError, AttributeError):
            continue
    raise ExtractionError("The speech service returned invalid business facts. Please try again.")


def extract(transcript: str, *, client=None) -> dict:
    """Extract and validate business facts, retrying malformed output once."""
    facts, _usage = extract_with_usage(transcript, client=client)
    return facts


if __name__ == "__main__":
    sample = "தம்பி, நான் Tata Finance வந்து பேசுறேங்க தம்பி. உன வண்டிக்கு finance முடிஞ்சிருச்சு. நீ payment பண்ணல. 5 தினம் முடிஞ்சிருச்சு. நீ எப்போ payment பண்ணிட்டாங்கன்னு சொல்லு தம்பி."
    transcript = input("Transcript (Enter for the original sample): ") or sample
    print(json.dumps(extract(transcript), indent=2, ensure_ascii=False))
