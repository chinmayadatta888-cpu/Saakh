"""Deterministic business calculations for saved entry rows."""

from datetime import date
from math import isclose, isfinite

MIN_DAYS_PER_WINDOW = 3


def _number(value, field):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f"{field} must be a finite number or null.")
    return value


def window_totals(entries):
    """Sum known amounts and count rows that cannot contribute to totals."""
    revenue = units_sold = costs = 0
    owed_by_person = {}
    paid_by_person = {}
    incomplete = 0
    for entry in entries:
        kind = entry["entry_type"]
        if kind == "sold":
            quantity = _number(entry.get("quantity"), "quantity")
            price = _number(entry.get("unit_price"), "unit_price")
            if quantity is None or price is None:
                incomplete += 1
            else:
                revenue += quantity * price
                units_sold += quantity
        elif kind in ("spent", "owed_to_me", "dues_paid"):
            amount = _number(entry.get("amount"), "amount")
            if amount is None:
                incomplete += 1
            elif kind == "spent":
                costs += amount
            elif kind == "owed_to_me":
                person = (entry.get("person") or "").strip().casefold()
                owed_by_person[person] = owed_by_person.get(person, 0) + amount
            else:
                person = (entry.get("person") or "").strip().casefold()
                paid_by_person[person] = paid_by_person.get(person, 0) + amount
        else:
            raise ValueError(f"Unknown entry type: {kind}")
    dues = sum(max(0, amount - paid_by_person.get(person, 0))
               for person, amount in owed_by_person.items())
    return {
        "revenue": revenue,
        "units_sold": units_sold,
        "costs": costs,
        "margin": revenue - costs,
        "dues": dues,
        "incomplete": incomplete,
    }


def _unit_cost_details(entries):
    # Compare an item only when its purchases have a single known unit.
    groups = {}
    incomplete_items = set()
    for entry in entries:
        if entry["entry_type"] != "spent":
            continue
        item = (entry.get("item") or "").strip().casefold()
        if not item:
            continue
        unit = (entry.get("unit") or "").strip().casefold()
        quantity = _number(entry.get("quantity"), "quantity")
        amount = _number(entry.get("amount"), "amount")
        if not unit or quantity is None or quantity <= 0 or amount is None:
            incomplete_items.add(item)
            continue
        group = groups.setdefault(item, {"unit": unit, "quantity": 0, "amount": 0})
        if group["unit"] != unit:
            incomplete_items.add(item)
        group["quantity"] += quantity
        group["amount"] += amount
    return {
        item: (group["quantity"], group["amount"], group["amount"] / group["quantity"], group["unit"])
        for item, group in groups.items()
        if item not in incomplete_items
    }


def unit_costs(entries):
    """Return quantity, total paid and cost per unit for comparable purchases."""
    return {item: values[:3] for item, values in _unit_cost_details(entries).items()}


def _recorded_days(entries):
    days = set()
    for entry in entries:
        value = entry.get("entry_date")
        if not isinstance(value, str):
            continue
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            continue
        if parsed.isoformat() == value:
            days.add(parsed)
    return len(days)


def _has_type(entries, kind):
    return any(entry["entry_type"] == kind for entry in entries)


def _purchase_units(entries):
    units = {}
    for entry in entries:
        if entry["entry_type"] != "spent":
            continue
        item = (entry.get("item") or "").strip().casefold()
        if item:
            unit = (entry.get("unit") or "").strip().casefold()
            units.setdefault(item, set()).add(unit)
    return units


def pick_action(now, prev, min_rise=0.10, dues_share=0.15):
    """Choose one action from the current and previous business windows."""
    now, prev = list(now), list(prev)
    t_now, t_prev = window_totals(now), window_totals(prev)
    days_now, days_prev = _recorded_days(now), _recorded_days(prev)
    totals = {"totals_now": t_now, "totals_prev": t_prev,
              "recorded_days_now": days_now, "recorded_days_prev": days_prev}

    def insufficient(reason):
        return {"rule": "insufficient_data", "reason": reason, **totals}

    # Dues are a current-window observation and do not require an earlier window.
    dues_action = None
    if days_now >= MIN_DAYS_PER_WINDOW and not t_now["incomplete"] and t_now["revenue"] > 0:
        share = t_now["dues"] / t_now["revenue"]
        if share >= dues_share:
            dues_action = {
                "rule": "dues_high", "dues": t_now["dues"], "revenue": t_now["revenue"],
                "share_pct": round(share * 100, 1), **totals,
            }

    if days_now < MIN_DAYS_PER_WINDOW or days_prev < MIN_DAYS_PER_WINDOW:
        return dues_action or insufficient("too_few_days")
    if (t_now["incomplete"] or t_prev["incomplete"]
        or not _has_type(now, "sold") or not _has_type(prev, "sold")
        or t_now["units_sold"] <= 0 or t_prev["units_sold"] <= 0
        or _has_type(now, "spent") != _has_type(prev, "spent")):
        return dues_action or insufficient("different_record_types")

    now_units, prev_units = _purchase_units(now), _purchase_units(prev)
    if any(len(units) > 1 for units in (*now_units.values(), *prev_units.values())):
        return dues_action or insufficient("unit_mismatch")
    if any(now_units[item] != prev_units[item] for item in now_units.keys() & prev_units.keys()):
        return dues_action or insufficient("unit_mismatch")

    current, previous = _unit_cost_details(now), _unit_cost_details(prev)
    common = {item for item in current if item in previous and current[item][3] == previous[item][3]}
    if current and previous and not common:
        return dues_action or insufficient("unit_mismatch")
    if any(now_units[item] != {""} and item not in common for item in now_units.keys() & prev_units.keys()):
        return dues_action or insufficient("different_record_types")
    best = None
    for item, (qty, _amount, new, unit) in current.items():
        if item not in common:
            continue
        _old_qty, _old_amount, old, old_unit = previous[item]
        if unit != old_unit or old <= 0:
            continue
        rise = (new - old) / old
        if (rise >= min_rise or isclose(rise, min_rise)) and (best is None or rise > best["rise"]):
            best = {"item": item, "qty": qty, "old": old, "new": new, "rise": rise}
    if best and t_now["units_sold"] > 0:
        extra_cost = best["qty"] * (best["new"] - best["old"])
        return {
            "rule": "input_cost_rise",
            "item": best["item"],
            "rise_pct": round(best["rise"] * 100, 1),
            "old_unit_cost": round(best["old"], 2),
            "new_unit_cost": round(best["new"], 2),
            "extra_cost_total": round(extra_cost, 2),
            "suggested_price_increase_per_unit": round(extra_cost / t_now["units_sold"], 2),
            **totals,
        }

    if dues_action:
        return dues_action

    if (
        not t_now["incomplete"] and not t_prev["incomplete"]
        and _has_type(now, "spent") and _has_type(prev, "spent")
        and t_now["units_sold"] > 0 and t_prev["margin"] > 0
        and t_now["margin"] < 0.85 * t_prev["margin"]
    ):
        return {
            "rule": "margin_drop", "margin_now": t_now["margin"],
            "margin_prev": t_prev["margin"], **totals,
        }
    return {"rule": "none", **totals}
