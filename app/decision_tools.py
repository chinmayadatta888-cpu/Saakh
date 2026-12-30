"""Deterministic business tools. Every amount comes from a supplied or stored fact."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP

from app import compute, store

CENT = Decimal("0.01")


def _decimal(value, name, *, minimum=Decimal("0")):
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be a finite number.")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{name} must be a finite number.") from None
    if not number.is_finite() or number < minimum:
        raise ValueError(f"{name} must be a finite number at least {minimum}.")
    return number


def _money(value):
    return float(_decimal(value, "money").quantize(CENT, rounding=ROUND_HALF_UP))


def _day_count(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 3650:
        raise ValueError(f"{name} must be a whole number of days from 0 to 3650.")
    return value


def _iso_day(value):
    if value is None:
        return datetime.now(store.INDIA_TIME).date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


def compute_product_margin(founder_id: int, product: str, selling_price, unit: str):
    """Calculate per-unit margin using the latest explicitly stored product cost."""
    product = (product or "").strip()
    unit = (unit or "").strip()
    if not product or not unit:
        raise ValueError("Product and unit are required.")
    price = _decimal(selling_price, "selling_price").quantize(CENT, rounding=ROUND_HALF_UP)
    cost = store.latest_product_cost(founder_id, product)
    if cost is None:
        return {"status": "insufficient_data", "reason": "unit_cost_missing",
                "product": product, "unit": unit}
    if cost["unit"].strip().casefold() != unit.casefold():
        return {"status": "insufficient_data", "reason": "unit_mismatch",
                "product": cost["product"], "stored_unit": cost["unit"], "requested_unit": unit,
                "cost_record_id": cost["id"]}
    unit_cost = _decimal(cost["unit_cost"], "stored_unit_cost").quantize(CENT, rounding=ROUND_HALF_UP)
    margin = (price - unit_cost).quantize(CENT, rounding=ROUND_HALF_UP)
    margin_pct = (margin / price * Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP) if price else None
    return {
        "status": "ok", "product": cost["product"], "unit": cost["unit"],
        "selling_price": float(price), "unit_cost": float(unit_cost),
        "margin_per_unit": float(margin), "margin_pct": float(margin_pct) if margin_pct is not None else None,
        "cost_record_id": cost["id"], "cost_source": cost["source"],
    }


def simulate_decision(
    founder_id: int,
    *,
    order_cost,
    customer_payment_amount,
    customer_payment_days: int,
    supplier_due_days: int,
    today=None,
):
    """Check the known cash gap before a proposed credit order is paid."""
    cost = _decimal(order_cost, "order_cost").quantize(CENT, rounding=ROUND_HALF_UP)
    customer_amount = _decimal(customer_payment_amount, "customer_payment_amount").quantize(
        CENT, rounding=ROUND_HALF_UP
    )
    customer_days = _day_count(customer_payment_days, "customer_payment_days")
    supplier_days = _day_count(supplier_due_days, "supplier_due_days")
    cash_record = store.latest_cash_position(founder_id)
    if cash_record is None:
        return {"status": "insufficient_data", "reason": "cash_position_missing"}

    start_day = _iso_day(today)
    payment_day = start_day + timedelta(days=customer_days)
    cash = _decimal(cash_record["amount"], "cash_position").quantize(CENT, rounding=ROUND_HALF_UP)
    incoming = Decimal("0.00")
    outgoing = Decimal("0.00")
    included_in = []
    included_out = []
    unscheduled = []
    commitments = store.list_business_commitments(founder_id)
    existing_customer_dues = compute.window_totals(store.list_entries(founder_id))["dues"]
    open_supplier_dues = sum(
        (_decimal(row["amount"], "supplier_due").quantize(CENT, rounding=ROUND_HALF_UP)
         for row in commitments if row["kind"] == "supplier_due"),
        Decimal("0.00"),
    )
    for row in commitments:
        if not row.get("due_on"):
            unscheduled.append(row["id"])
            continue
        due_day = date.fromisoformat(row["due_on"])
        if due_day > payment_day:
            continue
        amount = _decimal(row["amount"], "commitment_amount").quantize(CENT, rounding=ROUND_HALF_UP)
        if row["kind"] == "expected_cash_in":
            incoming += amount
            included_in.append(row["id"])
        else:
            outgoing += amount
            included_out.append(row["id"])

    proposed_cost_before_payment = cost if supplier_days <= customer_days else Decimal("0.00")
    projected_before_customer_payment = cash + incoming - outgoing - proposed_cost_before_payment
    cash_gap = max(Decimal("0.00"), -projected_before_customer_payment).quantize(CENT)
    projected_after_payment = projected_before_customer_payment + customer_amount
    status = "incomplete" if unscheduled else "ok"
    return {
        "status": status,
        "reason": "unscheduled_commitments" if unscheduled else None,
        "warning": cash_gap > 0 or bool(unscheduled),
        "current_cash": float(cash),
        "known_expected_in_before_payment": float(incoming),
        "known_committed_out_before_payment": float(outgoing),
        "existing_customer_dues_without_due_dates": float(existing_customer_dues),
        "open_supplier_dues": float(open_supplier_dues),
        "proposed_order_cost": float(cost),
        "proposed_cost_due_before_payment": float(proposed_cost_before_payment),
        "customer_payment_amount": float(customer_amount),
        "customer_payment_days": customer_days,
        "supplier_due_days": supplier_days,
        "cash_gap": float(cash_gap),
        "projected_cash_before_customer_payment": float(projected_before_customer_payment),
        "projected_cash_after_customer_payment": float(projected_after_payment),
        "cash_record_id": cash_record["id"],
        "included_in_commitment_ids": included_in,
        "included_out_commitment_ids": included_out,
        "unscheduled_commitment_ids": unscheduled,
        "basis_note": "Known dated commitments are counted; undated commitments and customer dues without due dates are excluded from projected cash.",
    }


def _format_amount(amount):
    value = _decimal(amount, "advance_amount").quantize(CENT, rounding=ROUND_HALF_UP)
    if value == value.to_integral_value():
        return f"₹{int(value):,}"
    return f"₹{value:,.2f}"


def cashflow_timeline(slots):
    """Evaluate a proposed order using explicitly timed business cash only."""
    required = ("order_value", "upfront_cost", "cash_on_hand", "expected_inflows", "committed_outflows")
    missing = [key for key in required if slots.get(key) is None]
    inflows = slots.get("expected_inflows") or []
    for index, row in enumerate(inflows):
        if row.get("amount") is None:
            missing.append(f"expected_inflows.{index}.amount")
        if row.get("within_window") is None:
            missing.append(f"expected_inflows.{index}.within_window")
    if missing:
        return {"status": "insufficient_data", "missing_fields": missing, "stance": "need_more_info"}
    cash = _decimal(slots["cash_on_hand"], "cash_on_hand")
    cost = _decimal(slots["upfront_cost"], "upfront_cost")
    value = _decimal(slots["order_value"], "order_value")
    incoming = sum((_decimal(row["amount"], "inflow") for row in inflows if row["within_window"]), Decimal(0))
    outgoing = sum((_decimal(amount, "outflow") for amount in slots["committed_outflows"]), Decimal(0))
    gap = max(Decimal(0), outgoing + cost - cash - incoming)
    advance = (gap / Decimal(100)).to_integral_value(rounding=ROUND_CEILING) * Decimal(100)
    if gap > 0 or value < cost:
        stance = "do_not_accept_as_is"
    elif value == cost or any(not row["within_window"] for row in inflows):
        stance = "accept_with_conditions"
    else:
        stance = "accept"
    options = (["ask_advance", "split_deliveries", "decline"] if gap > 0 else
               ["renegotiate", "decline"] if stance == "do_not_accept_as_is" else
               ["review_payment_terms", "accept_with_conditions"] if stance == "accept_with_conditions" else
               ["accept", "review_payment_terms"])
    costs = {"ask_advance": "requires customer agreement", "split_deliveries": "may delay completion",
             "decline": "forgoes this order", "renegotiate": "requires customer agreement",
             "review_payment_terms": "requires confirmation of timing", "accept_with_conditions": "depends on agreed terms",
             "accept": "requires the stated upfront funds"}
    return {"status": "ok", "stance": stance, "cash_gap": float(gap),
            "required_advance": float(advance), "included_inflows": float(incoming),
            "committed_outflows": float(outgoing), "cash_on_hand": float(cash),
            "upfront_cost": float(cost), "order_value": float(value),
            "options": options,
            "option_costs": {option: costs[option] for option in options}}


def draft_message(*, recipient: str, advance_amount, language: str, purpose="business order"):
    """Create a fixed, polite WhatsApp request draft with no invented details."""
    if language not in {"en-IN", "ta-IN", "te-IN"}:
        raise ValueError("Unsupported draft language.")
    recipient = (recipient or "").strip()
    if not recipient or len(recipient) > 100:
        raise ValueError("A short recipient label is required.")
    if purpose != "business order":
        raise ValueError("Only a business order advance request can be drafted.")
    amount = _decimal(advance_amount, "advance_amount").quantize(CENT, rounding=ROUND_HALF_UP)
    formatted = _format_amount(amount)
    messages = {
        "en-IN": f"Hello, could you please send an advance of {formatted} for the business order? Thank you.",
        "ta-IN": f"வணக்கம், வணிக ஆர்டருக்காக {formatted} முன்பணம் அனுப்ப முடியுமா? நன்றி.",
        "te-IN": f"నమస్కారం, వ్యాపార ఆర్డర్ కోసం {formatted} ముందస్తు మొత్తం పంపగలరా? ధన్యవాదాలు.",
    }
    return {
        "channel": "WhatsApp", "recipient": recipient, "language": language,
        "purpose": purpose, "advance_amount": float(amount),
        "message": messages[language], "is_draft": True,
    }
