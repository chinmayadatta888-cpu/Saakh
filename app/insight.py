"""Deterministic, approved insight text rendered in the founder's language."""

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

from app import compute, store
from app.i18n import get_language, get_string

_NUMBER = re.compile(r"(?<![A-Za-z0-9])[-+]?\d+(?:,\d{2,3})*(?:\.\d+)?")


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
    formatted = _format_number(value)
    return "-₹" + formatted[1:] if formatted.startswith("-") else "₹" + formatted


def _basis_numbers(value):
    if isinstance(value, bool):
        return set()
    if isinstance(value, (int, float)):
        return {Decimal(str(value))}
    if isinstance(value, dict):
        return set().union(*(_basis_numbers(item) for item in value.values())) if value else set()
    if isinstance(value, (list, tuple)):
        return set().union(*(_basis_numbers(item) for item in value)) if value else set()
    return set()


def text_is_grounded(text, basis):
    """Reject a template if it contains a numeric claim absent from computed facts."""
    if not isinstance(text, str) or not text.strip() or len(text) > 600:
        return False
    allowed = _basis_numbers(basis)
    allowed |= {number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for number in allowed}
    for match in _NUMBER.finditer(text.replace("-₹", "₹-")):
        if Decimal(match.group().replace(",", "")) not in allowed:
            return False
    return True


def template_text(basis, language="ta-IN"):
    """Render one approved localized sentence set; never ask a model to phrase it."""
    get_language(language)
    rule = basis.get("rule")
    if rule == "insufficient_data":
        reason = basis.get("reason")
        if reason not in {"too_few_days", "different_record_types", "unit_mismatch"}:
            raise ValueError("Unknown insufficient-data reason.")
        text = get_string(language, f"insufficient.{reason}")
    elif rule == "input_cost_rise":
        extra = basis.get("suggested_price_increase_per_unit")
        values = {
            "old": _format_number(basis["old_unit_cost"]),
            "new": _format_number(basis["new_unit_cost"]),
            "rise": _format_number(basis["rise_pct"]),
        }
        if extra is not None and Decimal(str(extra)) > 0:
            text = get_string(language, "insight.input_cost_rise", extra=_format_number(extra), **values)
        elif Decimal(str(basis.get("extra_cost_total", 0))) > 0:
            text = get_string(
                language, "insight.input_cost_rise_small",
                total=_format_number(basis["extra_cost_total"]), **values,
            )
        else:
            raise ValueError("The purchase-cost rise has no positive calculated cost basis.")
    elif rule == "dues_high":
        text = get_string(
            language, "insight.dues_high", dues=_format_number(basis["dues"]),
            share=_format_number(basis["share_pct"]),
        )
    elif rule == "margin_drop":
        text = get_string(
            language, "insight.margin_drop",
            previous=_format_rupees(basis["margin_prev"]),
            current=_format_rupees(basis["margin_now"]),
        )
    elif rule == "none":
        text = get_string(language, "insight.none")
    else:
        raise ValueError(f"Unknown insight rule: {rule}")
    if not text_is_grounded(text, basis):
        raise ValueError("The approved insight template contains an unsupported number.")
    return text


def make_insight(founder_id, turn_id=None, *, as_of=None, language=None):
    """Calculate the comparison and save its deterministic localized wording."""
    founder = store.get_founder(founder_id)
    if founder is None:
        raise ValueError("Founder profile was not found.")
    language = language or founder.get("language") or "ta-IN"
    get_language(language)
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
    text = template_text(basis, language)
    insight_id = store.save_insight(founder_id, turn_id, basis, text, language)
    return {"id": insight_id, "rule": basis["rule"], "text": text,
            "language": language, "basis": basis}
