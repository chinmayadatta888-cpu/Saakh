"""Safe arithmetic for the model: it may propose a number, and only Python works out what follows from it."""

import ast
from decimal import Decimal, DivisionByZero, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
import operator
import re

MAX_ITEMS = 6
LIMIT = Decimal(10) ** 12
_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
FIELDS = ("selling_price", "unit_cost", "packs_from_one", "extra_per_unit", "kept_per_unit", "quantity", "one_time_cost", "monthly_cost",
          "discount_percent", "wasted_percent", "credit_percent")
# The owner decides the rest, so the model may suggest them. These are facts, and a made-up one is an assumption.
_FACTS = ("unit_cost", "extra_per_unit", "kept_per_unit", "one_time_cost", "monthly_cost")


def tidy(value):
    """Whole rupees from ₹20 up, and at most two decimals below that."""
    step = Decimal(1) if abs(value) >= 20 else Decimal("0.01")
    value = Decimal(value).quantize(step, rounding=ROUND_HALF_UP)
    return int(value) if value == value.to_integral_value() else float(value)


class NotGiven(ValueError):
    """A cost that nobody gave, as "field amount". Costs are facts about the owner, so the model may not make one up quietly."""


def _cost(value, known):
    """A cost, and whether the owner or a record gave it."""
    number = evaluate(value) if isinstance(value, str) else _number(value)
    if number < 0:
        raise ValueError("out_of_range")
    return number, number in known or not number


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("not_a_number")
    number = Decimal(str(value))
    if not number.is_finite() or not 0 <= number <= LIMIT:
        raise ValueError("out_of_range")
    return number


def evaluate(expression):
    """Work out + - * / and brackets, with "10%" meaning a tenth. Nothing else is accepted."""
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", str(expression).replace(",", "").replace("₹", ""))
    if len(text) > 120:
        raise ValueError("too_long")

    def work(node):
        if isinstance(node, ast.Constant):
            return _number(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
            return _OPERATORS[type(node.op)](work(node.left), work(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -work(node.operand)
        raise ValueError("not_arithmetic")
    try:
        result = work(ast.parse(text.strip(), mode="eval").body)
    except (SyntaxError, DivisionByZero, InvalidOperation, RecursionError, MemoryError) as exc:
        raise ValueError("not_arithmetic") from exc
    if abs(result) > LIMIT:
        raise ValueError("out_of_range")
    return result


def calculate(calculations):
    """Named sums, for example {"name": "rent per day", "expression": "6000 / 30"}."""
    if not isinstance(calculations, list) or not 1 <= len(calculations) <= MAX_ITEMS:
        raise ValueError("invalid_calculations")
    rows = []
    for row in calculations:
        value = evaluate(row["expression"])
        # A minus sign is easily lost in speech, so it is said in words.
        rows.append({"name": str(row.get("name") or "")[:60], "result": tidy(abs(value)),
                     **({"is_negative": True} if value < 0 else {})})
    return {"status": "ok", "missing_fields": [], "results": rows}


class Mistake(ValueError):
    """Options that cannot be right, with an explanation that lets the model correct them."""


def _up(value):
    return int(value.to_integral_value(ROUND_CEILING))


# How many packs one costed unit makes: halves, quarters, and 200 g down to 1 g of a kg.
_PACKS = (2, 4, 5, 8, 10, 20, 40, 50, 100, 1000)


def _already_scaled(option, known):
    """True when unit_cost is the owner's cost worked out for one pack, such as 16 for 100 g at 160 a kg."""
    try:
        cost, extra, packs = (Decimal(str(option.get(field) or 0)) for field in ("unit_cost", "extra_per_unit",
                                                                                 "packs_from_one"))
    except InvalidOperation:
        return None
    if not cost or cost in known:
        return None
    for count in (packs,) if packs > 1 else _PACKS:
        if cost * count in known:
            return "without_extra"
        if extra and (cost - extra) * count in known:
            return "with_extra"
    return None


def _option(option, known):
    scaled = _already_scaled(option, known)
    if scaled:  # It was divided already, so it is not divided again.
        known = known | {Decimal(str(option["unit_cost"]))}
        option = {**option, "packs_from_one": None,
                  **({"extra_per_unit": None} if scaled == "with_extra" else {})}
    given, assumed = {}, []
    for field in FIELDS:
        if option.get(field) is None:
            continue
        if field not in _FACTS:
            value = evaluate(option[field]) if isinstance(option[field], str) else _number(option[field])
            if value < 0:
                raise ValueError("out_of_range")
        else:
            value, certain = _cost(option[field], known)
            if not certain:
                if option.get("cost_is_my_assumption") is not True:
                    raise NotGiven(f"{field} {option[field]}")
                assumed.append(field)
        if value:  # A zero only says that there is no such cost.
            given[field] = value
    price, cost, packs, extra_each, kept, quantity, once, monthly, discount, wasted, credit = (given.get(field) for field in FIELDS)
    if cost is not None or extra_each is not None:
        cost = (cost or 0) / (packs or 1) + (extra_each or 0)
    name = str(option.get("name") or "")[:60]
    if price is None and kept is None and not (quantity and cost):
        raise Mistake(f"Option '{name}' has no selling_price. Put the price you are considering in selling_price.")
    if price is not None and price == cost:
        raise Mistake(f"Option '{name}' has the selling price as its unit_cost. Use the owner's cost, or leave unit_cost "
                      "out if the owner did not give one.")
    if price and cost and price > cost * 4 and option.get("same_size_checked") is not True:
        raise Mistake(f"Option '{name}': {tidy(price)} is over 4 times the cost of {tidy(cost)}. The price must be for the "
                      f"same size as the cost. If {tidy(cost)} is right, try prices between {tidy(cost * Decimal('1.2'))} and "
                      f"{tidy(cost * 2)}. If not, use packs_from_one for a smaller pack.")
    result = {"name": name, **{field: tidy(value) for field, value in given.items()}}
    if packs or extra_each:
        result["cost_of_each"] = tidy(cost)
    if discount is not None:
        if discount > 100 or price is None:
            raise ValueError("invalid_discount")
        full, price = price, price * (100 - discount) / 100
        result["price_after_discount"], result["discount_amount"] = tidy(price), tidy(full - price)
    margin = kept if kept is not None else price - cost if price is not None and cost is not None else None
    if margin is not None:
        result["margin_per_unit" if margin >= 0 else "loss_per_unit"] = tidy(abs(margin))
        if price and margin >= 0:
            result["margin_percent_of_price"] = int((margin * 100 / price).to_integral_value(ROUND_HALF_UP))
        if discount and cost and quantity and margin > 0:
            result["quantity_needed_to_earn_the_same"] = _up((full - cost) * quantity / margin)
        if (once or monthly) and margin <= 0:
            result["never_breaks_even"] = True
        elif once:
            result["break_even_quantity"] = _up(once / margin)
        elif monthly:
            result["break_even_per_month"] = _up(monthly / margin)
            result["break_even_per_week"] = _up(monthly * 7 / margin / 30)
    if quantity is not None:
        if wasted and wasted > 100:
            raise ValueError("invalid_waste")
        sold, extra = quantity * (100 - (wasted or 0)) / 100, (once or 0) + (monthly or 0)
        if wasted:
            result["quantity_sold"] = tidy(sold)
        if price is not None:
            result["sales"] = tidy(price * sold)
        if cost is not None or extra:
            result["total_cost"] = tidy((cost or 0) * quantity + extra)
        if price is not None and cost is None and kept is None:
            result["left_after_known_costs"] = tidy(price * sold - extra)
        elif margin is not None:
            profit = (price * sold - cost * quantity if kept is None else kept * sold) - extra
            result["profit" if profit >= 0 else "loss"] = tidy(abs(profit))
    if credit and price is not None:
        if credit > 100:
            raise ValueError("invalid_credit")
        total = price * (quantity or 1)
        result["sold_on_credit"] = tidy(total * credit / 100)
        result["paid_now"] = tidy(total - total * credit / 100)
        if cost is not None:  # What the owner has spent and does not have back yet.
            result["own_money_waiting"] = tidy(max(cost * (quantity or 1) - (total - total * credit / 100), Decimal(0)))
    if assumed:
        result["you_assumed"] = assumed
    return result


def _best(rows):
    """The better of two routes for the same goods. A higher price or a bigger stock alone is never "better"."""
    if len(rows) < 2 or len({row.get("quantity") for row in rows}) > 1 or not any(
            row.get("one_time_cost") or row.get("monthly_cost") or row.get("wasted_percent") for row in rows):
        return None
    if all("left_after_known_costs" in row for row in rows):
        return max(rows, key=lambda row: row["left_after_known_costs"])["name"]
    if all("profit" in row or "loss" in row for row in rows):
        return max(rows, key=lambda row: row.get("profit", -row.get("loss", 0)))["name"]
    return None


def _differences(rows):
    """How each other option compares with the first, so that the model never has to subtract."""
    first, found = rows[0], []
    for row in rows[1:]:
        gap = {"name": f"{row['name']} against {first['name']}"}
        for field in ("selling_price", "quantity", "margin_per_unit", "sales", "profit", "left_after_known_costs"):
            if field in row and field in first and row[field] != first[field]:
                change = Decimal(str(row[field])) - Decimal(str(first[field]))
                gap[f"{field}_{'higher' if change > 0 else 'lower'}_by"] = tidy(abs(change))
                if field == "selling_price":
                    gap["price_change_percent"] = int((abs(change) * 100 / Decimal(str(first[field]))).to_integral_value(
                        ROUND_HALF_UP))
        if len(gap) > 1:
            found.append(gap)
    return found


def evaluate_options(options, known=frozenset()):
    """What each option earns and costs. `known` holds the numbers that the owner or a record gave."""
    if not isinstance(options, list) or not 1 <= len(options) <= MAX_ITEMS:
        raise ValueError("invalid_options")
    rows, refused = [], []
    for option in options:  # One wrong option does not spoil the others.
        try:
            rows.append(_option(option, known))
        except (NotGiven, Mistake) as exc:
            refused.append(exc)
    if not rows:
        raise refused[0]
    result = {"status": "ok", "missing_fields": [], "options": rows}
    if refused:
        result["left_out"] = [str(exc) for exc in refused]
    if len(rows) > 1 and _differences(rows):
        result["differences"] = _differences(rows)
    if _best(rows):
        result["earns_most"] = _best(rows)
    return result


def numbers_in(arguments, result):
    """The amounts that the model put in, which count as proposed once they have been worked through."""
    found, used = set(), {row["name"] for row in result.get("options", ())}
    for row in arguments.get("options") or []:
        if str(row.get("name") or "")[:60] not in used:
            continue
        for field in FIELDS:
            if isinstance(row.get(field), str):
                found.add(evaluate(row[field]))
            elif row.get(field) is not None:
                found.add(_number(row[field]))
    for row in arguments.get("calculations") or []:
        found |= {Decimal(n) for n in re.findall(r"\d+(?:\.\d+)?", str(row["expression"]).replace(",", ""))}
    return found
