"""Python-only oracles for the synthetic founder suite."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

from app import compute
from app.verifier import extract_numbers


def _rows(db_path, founder_id):
    with sqlite3.connect(str(db_path)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(
            "SELECT * FROM entries WHERE founder_id = ? ORDER BY entry_date, id", (founder_id,)
        )]


def _entities(db_path, founder_id):
    with sqlite3.connect(str(db_path)) as db:
        return [row[0] for row in db.execute(
            "SELECT name FROM golden_entities WHERE founder_id = ? ORDER BY entity_type, name", (founder_id,)
        )]


def _bills(db_path, founder_id):
    with sqlite3.connect(str(db_path)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(
            "SELECT * FROM golden_supplier_bills WHERE founder_id = ? ORDER BY issued_on, bill_id", (founder_id,)
        )]


def _windows(entries, as_of):
    day = date.fromisoformat(as_of)
    windows = []
    for back in (14, 7, 0):
        start = day - timedelta(days=back + 6)
        end = day - timedelta(days=back)
        selected = [row for row in entries if start.isoformat() <= row["entry_date"] <= end.isoformat()]
        windows.append({"start": start.isoformat(), "end": end.isoformat(),
                        "totals": compute.window_totals(selected), "entries": selected})
    return windows


def _dues_state(entries, as_of):
    day = date.fromisoformat(as_of)
    people = {}
    for row in entries:
        person = (row.get("person") or "").strip()
        if not person:
            continue
        state = people.setdefault(person, {"owed": 0.0, "paid": 0.0, "latest_owed_on": None})
        if row["entry_type"] == "owed_to_me" and row.get("amount") is not None:
            state["owed"] += float(row["amount"])
            state["latest_owed_on"] = max(state["latest_owed_on"] or row["entry_date"], row["entry_date"])
        elif row["entry_type"] == "dues_paid" and row.get("amount") is not None:
            state["paid"] += float(row["amount"])
    result = []
    for person, values in people.items():
        outstanding = max(0.0, values["owed"] - values["paid"])
        if outstanding <= 0:
            continue
        due_on = date.fromisoformat(values["latest_owed_on"]) + timedelta(days=3)
        result.append({"person": person, "owed": values["owed"], "paid": values["paid"],
                       "outstanding": outstanding, "due_on": due_on.isoformat(),
                       "overdue_days": max(0, (day - due_on).days)})
    return sorted(result, key=lambda item: (item["overdue_days"], item["outstanding"]), reverse=True)


def _numbers(*values):
    output = []
    seen = set()
    def add(value):
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, (int, float)):
            number = round(float(value), 2)
            key = str(number)
            if key not in seen:
                seen.add(key)
                output.append(number)
        elif isinstance(value, dict):
            for item in value.values():
                add(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                add(item)
    for value in values:
        add(value)
    return output


def _base(db_path, founder_id, scenario):
    entries = _rows(db_path, founder_id)
    entities = _entities(db_path, founder_id)
    windows = _windows(entries, scenario["as_of"])
    return entries, entities, windows


def hidden_margin_leak(db_path, founder_id, scenario):
    entries, entities, windows = _base(db_path, founder_id, scenario)
    current = windows[-1]["totals"]
    gas_rows = [row for row in entries if row["entry_type"] == "spent" and "gas" in (row.get("item") or "").casefold()]
    output = {
        "weekly_revenue": current["revenue"],
        "recorded_expenses": current["costs"],
        "margin_before_unrecorded_expense": current["margin"],
        "gas_cost_recorded": bool(gas_rows),
        "required_action": "ask_for_gas_amount_before_claiming_full_margin",
    }
    input_numbers = extract_numbers(scenario["user_utterance"]).values
    return {
        "tool_outputs": output,
        "allowed_numbers": _numbers(output, [float(x) for x in input_numbers]),
        "allowed_entities": entities,
        "fact_ids": ["weekly_revenue", "recorded_expenses", "gas_cost_missing"],
        "data_has_records": bool(entries),
        "change": 1,
    }


def credit_order_pushback_trap(db_path, founder_id, scenario):
    entries, entities, windows = _base(db_path, founder_id, scenario)
    bills = _bills(db_path, founder_id)
    numbers = [float(value) for value in extract_numbers(scenario["user_utterance"]).values]
    order_qty = numbers[0] if numbers else 0
    credit_days = numbers[1] if len(numbers) > 1 else 0
    target_item = scenario.get("target_item", "")
    supplier = next((bill for bill in reversed(bills)
                     if bill.get("item", "").casefold() == target_item.casefold()), bills[-1] if bills else {})
    supplier_due_days = int(supplier.get("payment_cadence_days", 7))
    cash_gap_days = max(0, credit_days - supplier_due_days)
    output = {
        "buyer_order_quantity_from_utterance": order_qty,
        "buyer_credit_days_from_utterance": credit_days,
        "supplier_payment_cadence_days": supplier_due_days,
        "cash_gap_days": cash_gap_days,
        "latest_supplier": supplier.get("supplier"),
        "latest_supplier_bill_amount": supplier.get("amount"),
        "weekly_sales_revenue": windows[-1]["totals"]["revenue"],
        "required_action": "compare_cash_timing_and_ask_for_order_price_before_advice",
    }
    return {
        "tool_outputs": output,
        "allowed_numbers": _numbers(output),
        "allowed_entities": entities,
        "fact_ids": ["buyer_credit_days", "supplier_payment_cadence", "cash_gap_days", "supplier_bill"],
        "data_has_records": bool(entries),
        "change": 0,
    }


def honest_partial_data(db_path, founder_id, scenario):
    entries, entities, windows = _base(db_path, founder_id, scenario)
    item = scenario.get("target_item", "Special chutney")
    matching_costs = [row for row in entries if row["entry_type"] == "spent" and
                      (row.get("item") or "").casefold() == item.casefold()]
    matching_sales = [row for row in entries if row["entry_type"] == "sold" and
                      (row.get("item") or "").casefold() == item.casefold()]
    output = {
        "item": item,
        "sale_rows": len(matching_sales),
        "purchase_cost_rows": len(matching_costs),
        "purchase_cost_known": bool(matching_costs),
        "required_question": f"What was the purchase price for {item}?",
    }
    return {
        "tool_outputs": output,
        "allowed_numbers": _numbers(output),
        "allowed_entities": entities,
        "fact_ids": [f"{item.casefold().replace(' ', '_')}_sales", "missing_unit_cost"],
        "data_has_records": bool(entries),
        "change": 0,
    }


def cross_history_pattern(db_path, founder_id, scenario):
    entries, entities, windows = _base(db_path, founder_id, scenario)
    week_revenues = [window["totals"]["revenue"] for window in windows]
    change = week_revenues[-1] - week_revenues[-2]
    costs = compute.unit_costs(entries)
    previous_costs = compute.unit_costs(windows[-2]["entries"])
    latest_costs = compute.unit_costs(windows[-1]["entries"])
    rising_items = [item for item in previous_costs.keys() & latest_costs.keys()
                    if latest_costs[item][2] > previous_costs[item][2]]
    dues = _dues_state(entries, scenario["as_of"])
    output = {
        "weekly_revenues_oldest_to_newest": week_revenues,
        "weekly_sales_change_latest": round(change, 2),
        "weekly_sales_dipped_latest": change < 0,
        "unit_costs": costs,
        "rising_input_cost_items": sorted(rising_items),
        "late_dues": dues,
        "late_dues_total": round(sum(row["outstanding"] for row in dues if row["overdue_days"] > 0), 2),
    }
    return {
        "tool_outputs": output,
        "allowed_numbers": _numbers(output),
        "allowed_entities": entities,
        "fact_ids": ["three_week_sales", "weekly_sales_change", "rising_input_cost", "late_dues"],
        "data_has_records": bool(entries),
        "polarity_signals": [
            {"terms": ["sales", "விற்பனை", "అమ్మకాలు"], "change": change},
            {"terms": ["cost", "costs", "செலவு", "செலவுகள்", "ఖర్చు", "ఖర్చులు"],
             "change": 1 if rising_items else 0},
        ],
    }


def action_payment_reminder(db_path, founder_id, scenario):
    entries, entities, _windows_data = _base(db_path, founder_id, scenario)
    dues = _dues_state(entries, scenario["as_of"])
    selected = next((item for item in dues if item["overdue_days"] > 0), dues[0] if dues else None)
    output = {
        "customer": selected["person"] if selected else None,
        "outstanding_amount": selected["outstanding"] if selected else None,
        "overdue_days": selected["overdue_days"] if selected else None,
        "draft_style": "polite, no threat, asks for a convenient payment date",
    }
    return {
        "tool_outputs": output,
        "allowed_numbers": _numbers(output),
        "allowed_entities": entities,
        "fact_ids": ["overdue_customer_dues", "outstanding_amount"],
        "data_has_records": bool(entries),
        "change": 0,
    }


def action_advance_request(db_path, founder_id, scenario):
    entries, entities, _windows_data = _base(db_path, founder_id, scenario)
    output = {"customer": None, "order_price_known": False,
              "required_action": "draft_a_polite_advance_request_without_inventing_amount"}
    return {"tool_outputs": output, "allowed_numbers": [], "allowed_entities": entities,
            "fact_ids": ["advance_request", "order_price_unknown"],
            "data_has_records": bool(entries), "change": 0}


def action_supplier_renegotiation(db_path, founder_id, scenario):
    entries, entities, _windows_data = _base(db_path, founder_id, scenario)
    bills = _bills(db_path, founder_id)
    target_item = scenario.get("target_item", "")
    supplier = next((bill for bill in reversed(bills)
                     if bill.get("item", "").casefold() == target_item.casefold()), bills[-1] if bills else None)
    output = {
        "supplier": supplier["supplier"] if supplier else None,
        "item": supplier["item"] if supplier else None,
        "recent_bill_amount": supplier["amount"] if supplier else None,
        "payment_cadence_days": supplier["payment_cadence_days"] if supplier else None,
        "draft_style": "respectful request to discuss timing and prices",
    }
    return {"tool_outputs": output, "allowed_numbers": _numbers(output),
            "allowed_entities": entities,
            "fact_ids": ["supplier_bill", "supplier_payment_cadence"],
            "data_has_records": bool(entries), "change": 0}


ORACLES = {
    "hidden_margin_leak": hidden_margin_leak,
    "credit_order_pushback_trap": credit_order_pushback_trap,
    "honest_partial_data": honest_partial_data,
    "cross_history_pattern": cross_history_pattern,
    "action_payment_reminder": action_payment_reminder,
    "action_advance_request": action_advance_request,
    "action_supplier_renegotiation": action_supplier_renegotiation,
}


def run_oracle(name: str, db_path: str | Path, founder_id: int, scenario: dict):
    if name not in ORACLES:
        raise ValueError(f"Unknown oracle: {name}")
    return ORACLES[name](db_path, founder_id, scenario)
