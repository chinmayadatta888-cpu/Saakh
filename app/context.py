"""What the model is told about the business before each turn, so that most turns need no tool call.

Python does all the arithmetic here. Dates are given as day counts, because every number in a reply
must match a number from this data, a tool result or the owner's own words.
"""

from datetime import date, datetime, timedelta

from app import compute, store

UNNAMED = "New founder"
DUES_TERM_DAYS = 3  # The same term store.py gives to every recorded debt.


def today():
    return datetime.now(store.INDIA_TIME).date()


def _rounded(value):
    value = round(float(value), 2)
    return int(value) if value == int(value) else value


def _week(rows):
    totals = compute.window_totals(rows)
    week = {"sales": _rounded(totals["revenue"]), "recorded_costs": _rounded(totals["costs"]),
            "sales_minus_recorded_costs": _rounded(totals["margin"]),
            "cost_per_unit": {item: _rounded(cost) for item, (_, _, cost) in compute.unit_costs(rows).items()}}
    if totals["incomplete"]:
        week["entries_missing_an_amount"] = totals["incomplete"]
    return week


def _change(now, before):
    change = {"sales": _rounded(now["sales"] - before["sales"]),
              "recorded_costs": _rounded(now["recorded_costs"] - before["recorded_costs"]),
              "cost_per_unit": {item: _rounded(cost - before["cost_per_unit"][item])
                                for item, cost in now["cost_per_unit"].items() if item in before["cost_per_unit"]}}
    if before["sales"]:
        change["sales_percent"] = _rounded(round((now["sales"] - before["sales"]) / before["sales"] * 100))
    return change


def _dues(rows, day):
    people = {}
    for row in rows:
        if row["entry_type"] in ("owed_to_me", "dues_paid") and row.get("amount") is not None:
            person = (row.get("person") or "").strip()
            debt = people.setdefault(person.casefold(), {"person": person, "amount": 0, "since": None})
            owed = row["entry_type"] == "owed_to_me"
            debt["amount"] += row["amount"] if owed else -row["amount"]
            if owed:
                debt["since"] = row["entry_date"]
    return [{"person": debt["person"], "amount": _rounded(debt["amount"]), "days_overdue": max(
                0, (day - date.fromisoformat(debt["since"])).days - DUES_TERM_DAYS)}
            for debt in people.values() if debt["amount"] > 0 and debt["since"]]


def _commitment(row, day):
    item = {key: row[key] for key in ("kind", "amount", "party", "description") if row.get(key) is not None}
    if row.get("due_on"):
        item["due_in_days"] = (date.fromisoformat(row["due_on"]) - day).days
    return item


def build(founder_id):
    """The owner and their recorded business, without empty sections."""
    day = today()
    rows = [row for row in store.list_entries(founder_id) if row["entry_date"] <= day.isoformat()]
    founder = store.get_founder(founder_id) or {}
    name = (founder.get("display_name") or "").strip()
    cash = store.latest_cash_position(founder_id)
    result = {
        "owner": {"name": name} if name and name != UNNAMED else None,
        "cash_in_hand_recorded": _rounded(cash["amount"]) if cash else None,
        "money_owed_to_owner": _dues(rows, day),
        "payments_planned": [_commitment(row, day) for row in store.list_business_commitments(founder_id)[-10:]],
    }
    if rows:
        weeks = []
        for back in (0, 7, 14):
            first, last = ((day - timedelta(days=back + n)).isoformat() for n in (6, 0))
            weeks.append([row for row in rows if first <= row["entry_date"] <= last])
        summaries = [_week(week) for week in weeks]
        for label, week, summary in zip(("last_7_days", "week_before", "two_weeks_before"), weeks, summaries):
            result[label] = summary if week else None
        if weeks[0] and weeks[1]:
            result["change_from_week_before"] = _change(*summaries[:2])
        result["recent_entries"] = [
            {key: row[key] for key in ("entry_type", "item", "person", "quantity", "unit", "unit_price", "amount")
             if row.get(key) is not None} for row in rows[-8:]]
    return {key: value for key, value in result.items() if value} or {"records": "nothing recorded yet"}
