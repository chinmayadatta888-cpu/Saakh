"""Deterministic business calculations for saved entry rows."""

from math import isclose, isfinite


def _number(value, field):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f"{field} must be a finite number or null.")
    return value


def window_totals(entries):
    """Sum known amounts and count rows that cannot contribute to totals."""
    revenue = units_sold = costs = dues = 0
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
        elif kind in ("spent", "owed_to_me"):
            amount = _number(entry.get("amount"), "amount")
            if amount is None:
                incomplete += 1
            elif kind == "spent":
                costs += amount
            else:
                dues += amount
        else:
            raise ValueError(f"Unknown entry type: {kind}")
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


def pick_action(now, prev, min_rise=0.10, dues_share=0.15):
    """Choose one action from the current and previous business windows."""
    now, prev = list(now), list(prev)
    t_now, t_prev = window_totals(now), window_totals(prev)
    totals = {"totals_now": t_now, "totals_prev": t_prev}
    if not now:
        return {"rule": "none", "reason": "no_current_data", **totals}

    if not t_now["incomplete"] and not t_prev["incomplete"]:
        current, previous = _unit_cost_details(now), _unit_cost_details(prev)
        best = None
        for item, (qty, _amount, new, unit) in current.items():
            if item not in previous:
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

    if not t_now["incomplete"] and t_now["revenue"] > 0:
        share = t_now["dues"] / t_now["revenue"]
        if share >= dues_share:
            return {
                "rule": "dues_high", "dues": t_now["dues"], "revenue": t_now["revenue"],
                "share_pct": round(share * 100, 1), **totals,
            }

    if (
        not t_now["incomplete"] and not t_prev["incomplete"]
        and t_now["units_sold"] > 0 and t_prev["margin"] > 0
        and t_now["margin"] < 0.85 * t_prev["margin"]
    ):
        return {
            "rule": "margin_drop", "margin_now": t_now["margin"],
            "margin_prev": t_prev["margin"], **totals,
        }
    result = {"rule": "none", **totals}
    if t_now["incomplete"] or t_prev["incomplete"]:
        result["reason"] = "incomplete_data"
    return result
