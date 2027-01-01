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
    prices = {(row.get("item") or "").strip().casefold(): _rounded(row["unit_price"]) for row in rows
              if row["entry_type"] == "sold" and row.get("unit_price") is not None}
    week = {"sales": _rounded(totals["revenue"]), "recorded_costs": _rounded(totals["costs"]),
            "sales_minus_recorded_costs": _rounded(totals["margin"]),
            "selling_price": prices,
            "purchase_cost_per_unit": {item: _rounded(cost) for item, (_, _, cost) in compute.unit_costs(rows).items()}}
    if totals["incomplete"]:
        week["entries_missing_an_amount"] = totals["incomplete"]
    return week


def _moved(now, before):
    """The direction in words and the size without a sign, so that neither can be misread."""
    change = _rounded(now - before)
    if not change:
        return "unchanged"
    moved = {"went": "up" if change > 0 else "down", "by": abs(change)}
    if before > 0:
        moved["percent"] = round(abs(change) / before * 100)
    return moved


def _changes(now, before):
    costs, old = now["purchase_cost_per_unit"], before["purchase_cost_per_unit"]
    return {"sales": _moved(now["sales"], before["sales"]),
            "recorded_costs": _moved(now["recorded_costs"], before["recorded_costs"]),
            "purchase_cost_per_unit": {item: _moved(cost, old[item]) for item, cost in costs.items() if item in old}}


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
    return [{"customer": debt["person"], "must_pay_us": _rounded(debt["amount"]), "days_overdue": max(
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
        "not_recorded": None if cash else [
            "cash in hand. It is needed only to judge an order or a purchase, not for sales, costs or profit. "
            "sales_minus_recorded_costs is not cash in hand."],
        "customers_who_owe_us": _dues(rows, day),
        "payments_planned": [_commitment(row, day) for row in store.list_business_commitments(founder_id)[-10:]],
    }
    if rows:
        weeks = []
        for back in (0, 7, 14):
            first, last = ((day - timedelta(days=back + n)).isoformat() for n in (6, 0))
            weeks.append([row for row in rows if first <= row["entry_date"] <= last])
        summaries = [_week(week) for week in weeks]
        result["weeks"] = [{"week": label, "days": 7, **summary} for label, week, summary in zip(
            ("this week", "last week", "the week before last"), weeks, summaries) if week]
        result["weeks_shown"] = len(result["weeks"])
        if weeks[0] and weeks[1]:
            result["this_week_against_last_week"] = _changes(*summaries[:2])
        if weeks[1] and weeks[2]:
            result["last_week_against_the_week_before"] = _changes(*summaries[1:])
        result["recent_entries"] = [
            {key: row[key] for key in ("entry_type", "item", "person", "quantity", "unit", "unit_price", "amount")
             if row.get(key) is not None} for row in rows[-8:]]
    return {key: value for key, value in result.items() if value}
