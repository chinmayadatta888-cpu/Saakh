"""Turn calculated business actions into short Tamil and English explanations."""

import json
import os
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

from app import compute, store

_NUMBER = re.compile(r"(?<![A-Za-z0-9])[-+]?\d+(?:,\d{2,3})*(?:\.\d+)?")
_NUMBER_WORD = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    r"thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|lakh|crore)\b",
    re.IGNORECASE,
)
_TAMIL_NUMBER_WORD = re.compile(
    r"இரண்டு|மூன்று|நான்கு|ஐந்து|ஆறு|ஏழு|எட்டு|ஒன்பது|பத்து|நூறு|ஆயிரம்|லட்சம்|கோடி"
)

_WORDING_SCHEMA = {
    "type": "object",
    "properties": {"variant": {"type": "string", "enum": ["standard", "brief"]}},
    "required": ["variant"],
    "additionalProperties": False,
}
_TAMIL_ITEMS = {
    "oil": "எண்ணெய்", "cooking oil": "சமையல் எண்ணெய்", "groundnut oil": "கடலை எண்ணெய்",
    "coconut oil": "தேங்காய் எண்ணெய்", "rice": "அரிசி", "milk": "பால்", "tea": "தேநீர்",
    "coffee": "காபி", "flour": "மாவு", "wheat flour": "கோதுமை மாவு", "sugar": "சர்க்கரை",
    "salt": "உப்பு", "eggs": "முட்டை", "onion": "வெங்காயம்", "tomato": "தக்காளி",
    "vegetables": "காய்கறிகள்", "ghee": "நெய்", "tea powder": "தேயிலைத் தூள்",
}
WORDING_VARIANTS = ("standard", "brief")
WORDING_MODELS = ("sarvam-105b", "sarvam-105b-conversations")


def _format_number(value):
    number = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if number < 0 else ""
    whole, fraction = f"{abs(number):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.append(head[-2:])
        head = head[:-2]
    grouped = ",".join([*reversed(groups), tail])
    return sign + grouped + (("." + fraction.rstrip("0")) if fraction != "00" else "")


def _format_rupees(value):
    number = _format_number(value)
    return "-₹" + number[1:] if number.startswith("-") else "₹" + number


def _basis_numbers(value):
    if isinstance(value, bool):
        return set()
    if isinstance(value, (int, float)):
        return {Decimal(str(value))}
    if isinstance(value, dict):
        return set().union(*(_basis_numbers(v) for v in value.values())) if value else set()
    if isinstance(value, (list, tuple)):
        return set().union(*(_basis_numbers(v) for v in value)) if value else set()
    return set()


def wording_is_grounded(wording, basis):
    """Check that the wording contains only numeric values present in the basis."""
    if not isinstance(wording, dict) or set(wording) != {"text_ta", "text_en"}:
        return False
    tamil, english = wording["text_ta"], wording["text_en"]
    if not all(isinstance(text, str) and 0 < len(text.strip()) <= 600 for text in (tamil, english)):
        return False
    if not re.search(r"[\u0B80-\u0BFF]", tamil) or not re.search(r"[A-Za-z]", english):
        return False
    allowed = _basis_numbers(basis)
    allowed |= {n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for n in allowed}
    for text in (tamil, english):
        if _NUMBER_WORD.search(text) or _TAMIL_NUMBER_WORD.search(text):
            return False
        for match in _NUMBER.finditer(text.replace("-₹", "₹-")):
            if Decimal(match.group().replace(",", "")) not in allowed:
                return False
    return True


def template_wording(basis, variant="standard"):
    """Render a Tamil and English explanation from calculated facts."""
    if variant not in WORDING_VARIANTS:
        raise ValueError("Unknown wording variant.")
    brief = variant == "brief"
    rule = basis["rule"]
    if rule == "insufficient_data":
        messages = {
            "too_few_days": (
                "ஒப்பிடப் போதுமான நாட்களின் பதிவுகள் இல்லை. மேலும் சில நாட்களின் விற்பனை மற்றும் செலவுகளைப் பதிவு செய்யலாம்.",
                "There are too few recorded days to compare. Record sales and expenses over more days.",
            ),
            "different_record_types": (
                "இரு காலங்களிலும் ஒப்பிடக்கூடிய விற்பனை மற்றும் தேவையான செலவு விவரங்கள் வேண்டும். விடுபட்ட விவரங்களை மேலும் நாட்களுக்குப் பதிவு செய்யலாம்.",
                "We need comparable sales and any required expense details in both periods. Record the missing details over more days.",
            ),
            "unit_mismatch": (
                "இரு காலங்களிலும் ஒரே பொருளை ஒரே அலகில் வாங்கிய பதிவுகள் வேண்டும். ஒரே அலகில் வாங்கிய விவரங்களை மேலும் நாட்களுக்குப் பதிவு செய்யலாம்.",
                "We need purchases of the same item in the same unit in both periods. Record the item and unit over more days.",
            ),
        }
        if basis.get("reason") not in messages:
            raise ValueError("Unknown insufficient-data reason.")
        tamil, english = messages[basis["reason"]]
        return {"text_ta": tamil, "text_en": english}
    if rule == "input_cost_rise":
        item = basis["item"]
        item_label = " ".join(str(item).split())[:100]
        item_ta = _TAMIL_ITEMS.get(item_label.casefold(), "‘" + item_label + "’")
        rise = _format_number(basis["rise_pct"])
        extra_value = basis["suggested_price_increase_per_unit"]
        extra = _format_number(extra_value)
        if extra_value > 0:
            cost_ta = f"இப்போதைய விற்பனை அளவில், விற்ற ஒவ்வொரு பொருளுக்கும் சுமார் ₹{extra} கூடுதல் செலவாகும்."
            cost_en = f"At the current sales volume, the estimated extra cost is ₹{extra} per unit sold."
        else:
            # The rounded estimate can be zero. Avoid claiming an amount absent from the basis.
            if Decimal(str(basis.get("extra_cost_total", 0))) <= 0:
                cost_ta = "வாங்கும் செலவு உயர்ந்துள்ளதால், விற்பனை விலையைப் பார்க்கலாம்."
                cost_en = "The purchase cost rose. Consider reviewing the selling price."
            else:
                cost_ta = f"பதிவிட்ட அளவில் மொத்தக் கூடுதல் செலவு சுமார் ₹{_format_number(basis['extra_cost_total'])}."
                cost_en = f"The estimated total extra cost at the recorded purchase quantity is ₹{_format_number(basis['extra_cost_total'])}."
        if brief:
            return {
                "text_ta": f"{item_ta} வாங்கும் விலை {rise}% உயர்ந்துள்ளது. {cost_ta} விற்பனை விலையைப் பரிசீலிக்கலாம்.",
                "text_en": f"The purchase cost of {item_label} rose by {rise}%. {cost_en} Review the selling price.",
            }
        return {
            "text_ta": f"{item_ta} வாங்கும் விலை {rise}% உயர்ந்துள்ளது. {cost_ta} விற்பனை விலையை மாற்ற வேண்டுமா என்று பார்க்கலாம்.",
            "text_en": f"The purchase cost of {item_label} rose by {rise}%. {cost_en} Consider reviewing the selling price.",
        }
    if rule == "dues_high":
        dues, share = _format_number(basis["dues"]), _format_number(basis["share_pct"])
        if brief:
            return {
                "text_ta": f"வாடிக்கையாளர்களின் நிலுவை ₹{dues}. இது விற்பனைத் தொகையில் {share}%. நிலுவை குறித்து அவர்களிடம் கேட்கலாம்.",
                "text_en": f"Customers owe ₹{dues}, or {share}% of sales. Consider asking about the outstanding payments.",
            }
        return {
            "text_ta": f"வாடிக்கையாளர்கள் இன்னும் தர வேண்டிய தொகை ₹{dues}. இது விற்பனைத் தொகையில் {share}%. நிலுவைத் தொகை குறித்து அவர்களிடம் கேட்கலாம்.",
            "text_en": f"Customers owe ₹{dues}, which is {share}% of sales. Consider contacting them about the outstanding payments.",
        }
    if rule == "margin_drop":
        old, new = _format_rupees(basis["margin_prev"]), _format_rupees(basis["margin_now"])
        if brief:
            return {
                "text_ta": f"செலவைக் கழித்த பின் மீதமுள்ள தொகை {old} இலிருந்து {new} ஆகக் குறைந்துள்ளது. விற்பனையையும் செலவையும் பார்க்கலாம்.",
                "text_en": f"The amount left after expenses fell from {old} to {new}. Review sales and expenses.",
            }
        return {
            "text_ta": f"விற்பனைத் தொகையிலிருந்து செலவைக் கழித்த பின் மீதமுள்ள தொகை {old} இலிருந்து {new} ஆகக் குறைந்துள்ளது. விற்பனையிலோ செலவிலோ என்ன மாறியது என்று பார்க்கலாம்.",
            "text_en": f"The amount left after expenses fell from {old} to {new}. Check what changed in sales or expenses.",
        }
    if rule == "none":
        if basis.get("reason") == "incomplete_data":
            return {
                "text_ta": "சில பதிவுகளில் விலை அல்லது தொகை விடுபட்டுள்ளது. அவற்றைப் பூர்த்தி செய்தால் ஒப்பிடலாம்." if not brief else "சில பதிவுகள் முழுமையாக இல்லை. விடுபட்ட தொகைகளைப் பதிவு செய்யலாம்.",
                "text_en": "There are too few complete records to compare. Try recording the missing prices or amounts.",
            }
        if basis.get("reason") == "no_current_data":
            return {
                "text_ta": "இந்தக் காலத்துக்கான பதிவுகள் இல்லை. விற்பனையையும் செலவுகளையும் பதிவு செய்யலாம்." if not brief else "இந்தக் காலத்துக்கான பதிவுகள் இன்னும் இல்லை.",
                "text_en": "There are no records for this period. Record sales and expenses to start." if not brief else "There are no records for this period.",
            }
        if basis.get("reason") == "insufficient_history":
            return {
                "text_ta": "முந்தைய காலத்துடன் ஒப்பிடப் போதுமான பதிவுகள் இல்லை. விற்பனையையும் செலவுகளையும் தொடர்ந்து பதிவு செய்யலாம்." if not brief else "முந்தைய காலத்துடன் ஒப்பிடப் போதுமான பதிவுகள் இல்லை.",
                "text_en": "There are too few earlier records for comparison. Keep recording sales and expenses." if not brief else "There are too few earlier records for comparison.",
            }
        if brief:
            return {"text_ta": "பதிவுகளில் பெரிய மாற்றம் தெரியவில்லை.", "text_en": "The records show no major change."}
        return {
            "text_ta": "பதிவுகளில் பெரிய மாற்றம் தெரியவில்லை. இன்றைய விற்பனை எப்படி இருந்தது என்று பார்க்கலாம்.",
            "text_en": "The records show no major change. How were sales today?",
        }
    raise ValueError(f"Unknown insight rule: {rule}")


def wording_matches_template(wording, basis):
    """Accept only a complete, locally rendered wording pair."""
    return any(wording == template_wording(basis, variant) for variant in WORDING_VARIANTS)


def wording_request(basis, model="sarvam-105b"):
    """Build a bounded request that lets the model select local wording."""
    if model not in WORDING_MODELS:
        raise ValueError("Unsupported wording model.")
    choices = {variant: template_wording(basis, variant)["text_ta"] for variant in WORDING_VARIANTS}
    return {
        "model": model,
        "reasoning_effort": None,
        "max_tokens": 80,
        "temperature": 0.2,
        "request_options": {"max_retries": 0, "timeout_in_seconds": 45},
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "tamil_wording_choice", "strict": True, "schema": _WORDING_SCHEMA},
        },
        "messages": [
            {"role": "system", "content": (
                "Choose the clearer Tamil wording for a small business owner. "
                "Prefer natural, easy-to-say Tamil. Return only the requested variant identifier."
            )},
            {"role": "user", "content": json.dumps(choices, ensure_ascii=False)},
        ],
    }


def parse_wording_choice(content, basis):
    choice = json.loads(content)
    if not isinstance(choice, dict) or set(choice) != {"variant"} or choice["variant"] not in WORDING_VARIANTS:
        raise ValueError("Invalid wording choice.")
    return template_wording(basis, choice["variant"])


def write_with_sarvam(basis, *, model="sarvam-105b"):
    """Make one live, potentially billed wording-selection call."""
    from sarvamai import SarvamAI

    client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
    response = client.chat.completions_v2(**wording_request(basis, model))
    return parse_wording_choice(response.choices[0].message.content, basis)


def make_insight(founder_id, turn_id=None, *, as_of=None, writer=None):
    """Calculate and save an insight. The default writer is local and free."""
    if as_of is None:
        day = datetime.now(store.INDIA_TIME).date()
    elif isinstance(as_of, str):
        day = date.fromisoformat(as_of)
    else:
        day = as_of
    current = store.list_entries(founder_id, (day - timedelta(days=6)).isoformat(), day.isoformat())
    previous = store.list_entries(
        founder_id, (day - timedelta(days=13)).isoformat(), (day - timedelta(days=7)).isoformat()
    )
    basis = compute.pick_action(current, previous)
    wording = None
    source = "template"
    if writer is not None:
        try:
            candidate = writer(basis)
            if wording_matches_template(candidate, basis) and wording_is_grounded(candidate, basis):
                wording, source = candidate, "model"
        except Exception:
            # The local template also works when a model call or parsing fails.
            pass
    if wording is None:
        wording = template_wording(basis)
    insight_id = store.save_insight(founder_id, turn_id, basis, wording["text_ta"], wording["text_en"])
    return {"id": insight_id, "rule": basis["rule"], "basis": basis, "wording_source": source, **wording}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Generate and save a local, template-based insight.")
    parser.add_argument("--founder-id", type=int, required=True)
    parser.add_argument("--as-of", help="Last business date in YYYY-MM-DD format")
    args = parser.parse_args()
    result = make_insight(args.founder_id, as_of=args.as_of)
    print(json.dumps(result, ensure_ascii=False, indent=2))
