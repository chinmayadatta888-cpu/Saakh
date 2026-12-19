import os, json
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
    },
    "required": ["sold", "spent", "owed_to_me"],
    "additionalProperties": False,
}

system = (
    "You extract a small shop owner's daily business facts from a spoken transcript "
    "(Tamil, English or mixed). Amounts are in rupees. Extract ONLY what was said. "
    "If a number was not stated, use null. Never guess or calculate totals. "
    "For sold items, unit_price is the stated price per unit. For spent items, "
    "quantity and unit describe the purchase and amount is the total paid. "
    "Use null for an unstated purchase quantity or unit. "
    "Write item and person names in English letters."
)

def extract(transcript: str) -> dict:
    """Extract business facts from a Tamil, English, or mixed transcript."""
    client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
    response = client.chat.completions(
        model="sarvam-105b",
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": transcript},
        ],
        reasoning_effort=None,
        request_options={"additional_body_parameters": {
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "daily_record", "strict": True, "schema": schema}}
        }},
    )
    return json.loads(response.choices[0].message.content)


if __name__ == "__main__":
    sample = "தம்பி, நான் Tata Finance வந்து பேசுறேங்க தம்பி. உன வண்டிக்கு finance முடிஞ்சிருச்சு. நீ payment பண்ணல. 5 தினம் முடிஞ்சிருச்சு. நீ எப்போ payment பண்ணிட்டாங்கன்னு சொல்லு தம்பி."
    transcript = input("Transcript (Enter for the original sample): ") or sample
    print(json.dumps(extract(transcript), indent=2, ensure_ascii=False))
