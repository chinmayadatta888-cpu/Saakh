"""Safe arithmetic for the model: it may propose a number, and only Python works out what follows from it."""

import ast
from decimal import Decimal, DivisionByZero, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
import operator
import re

MAX_ITEMS = 6
LIMIT = Decimal(10) ** 12
_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
FIELDS = ("selling_price", "unit_cost", "packs_from_one", "extra_per_unit", "kept_per_unit", "quantity", "one_time_cost", "monthly_cost",
          "discount_percent", "wasted_percent", "credit_percent", "margin_percent")
# The owner decides the rest, so the model may suggest them. These are facts, and a made-up one is an assumption.
_FACTS = ("unit_cost", "extra_per_unit", "kept_per_unit", "one_time_cost", "monthly_cost", "margin_percent")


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


def _percent(value):
    """15 and 15% mean the same inside a function."""
    return value * 100 if 0 < value < 1 else value


def cost_from_margin(price, percent, basis="price"):
    """What the goods cost when the margin is a share of the price, or of the cost ("markup")."""
    percent = _percent(percent)
    if basis == "cost":
        return price * 100 / (100 + percent)
    if percent >= 100:
        raise ValueError("invalid_margin")
    return price * (100 - percent) / 100


# What can go wrong costs `loss`, what goes right earns `gain`: how often must it go right, in percent?
_FUNCTIONS = {
    "cost_if_margin_on_price": lambda price, percent: cost_from_margin(price, percent),
    "cost_if_margin_on_cost": lambda price, percent: cost_from_margin(price, percent, "cost"),
    "margin_on_price": lambda price, cost: (price - cost) * 100 / price,
    "margin_on_cost": lambda price, cost: (price - cost) * 100 / cost,
    "break_even_chance": lambda gain, loss: loss * 100 / (gain + loss),
}


def _plain(expression):
    """The expression without commas and rupee signs, and with "15% of 4000" as a product."""
    text = str(expression).replace("₹", "")
    try:  # In a function, 100,150 may be its two arguments.
        calls = [node for node in ast.walk(ast.parse(text.replace("%", "").strip(), mode="eval")) if isinstance(node, ast.Call)]
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        calls = []
    if not calls or any(len(node.args) != 2 for node in calls):
        text = re.sub(r"(?<=\d),(?=\d)", "", text)
    return re.sub(r"(\d+(?:\.\d+)?)\s*%(?:\s*of\b\s*)?", lambda m: f"({m[1]}/100)" + ("*" if "of" in m[0] else ""), text)


def evaluate(expression, earlier=None):
    """Work out + - * / and brackets, with "10%" meaning a tenth, and the functions above. `earlier` holds results
    that may be used by name, such as r1. Nothing else is accepted."""
    text = _plain(expression)
    if len(text) > 160:
        raise ValueError("too_long")

    def work(node):
        if isinstance(node, ast.Constant):
            return _number(node.value)
        if isinstance(node, ast.Name) and node.id in (earlier or {}):
            return earlier[node.id]
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS
                and len(node.args) == 2 and not node.keywords):
            return _FUNCTIONS[node.func.id](*map(work, node.args))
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


# Turning a month into days, or halving, adds no new fact.
_NEUTRAL = {Decimal(n) for n in (2, 4, 7, 12, 30, 52, 100, 365)}
SHARES = frozenset(Decimal(n) for n in (25, 50, 75))


def _chain(calculations, known, percents=frozenset()):
    """Each row with its exact value, and whether it follows only from the owner's own numbers."""
    earlier, traced, names = {}, {}, {}
    for position, row in enumerate(calculations, 1):
        expression = str(row["expression"])
        for name in sorted(names, key=len, reverse=True):  # A step may also be called by the name it was given.
            expression = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", names[name], expression, flags=re.I)
        value = evaluate(expression, earlier)

        def from_owner(n):
            return (n in known or n in percents or n in _NEUTRAL or n * 100 in percents | SHARES
                    or (n - 1) * 100 in percents or (1 - n) * 100 in percents)
        plain = re.sub(r"\((?:25|50|75)/100\)", "", _plain(expression))
        mine = all(from_owner(Decimal(n)) for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", plain)) and all(
            traced[step] for step in re.findall(r"\br\d+\b", expression) if step in traced)
        step = f"r{position}"
        earlier[step], traced[step] = value, mine
        label = str(row.get("name") or "").strip()
        for name in {label, re.sub(r"\W+", "_", label)}:
            if re.search(r"[^\W\d]", name) and name not in _FUNCTIONS and not re.fullmatch(r"r\d+", name):
                names[name] = step
        yield row, value, mine


def owner_results(calculations, known, percents=frozenset()):
    """Results that follow from the owner's own numbers alone. They are as good as said by the owner."""
    return {n for _row, value, mine in _chain(calculations, known, percents) if mine and value >= 0
            for n in (value, Decimal(str(tidy(value))))}


def calculate(calculations):
    """Named sums, for example {"name": "rent per day", "expression": "6000 / 30"}. Later ones may use r1, r2 and so on."""
    if not isinstance(calculations, list) or not 1 <= len(calculations) <= MAX_ITEMS:
        raise ValueError("invalid_calculations")
    rows = []
    for row, value, _mine in _chain(calculations, frozenset()):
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


def _margin_behind(price, cost, percents):
    """The owner's own margin that explains this cost, as (percent, basis), if one does."""
    for percent in sorted(percents):
        for basis in ("price", "cost"):
            if 0 < percent < 100 and abs(cost_from_margin(price, percent, basis) - cost) <= max(Decimal("0.5"), price / 2000):
                return percent, basis
    return None


def _cost_from_margin(option, known, percents):
    """Fill in the cost when the owner gave a margin instead. Returns the option, the known numbers and what was used."""
    price, cost, percent = (option.get(field) for field in ("selling_price", "unit_cost", "margin_percent"))
    if price is None or option.get("packs_from_one") or option.get("extra_per_unit"):
        return option, known, {}
    price, _ = _cost(price, known)
    if cost:
        cost, certain = _cost(cost, known)
        behind = None if certain else _margin_behind(price, cost, percents)
        option = {key: value for key, value in option.items() if key != "margin_percent"}
        if not behind:
            return option, known, {}
        (percent, basis), option = behind, {**option, "unit_cost": float(cost)}
    elif percent:
        percent, _ = _cost(percent, known)
        percent, basis = _percent(percent), "cost" if option.get("margin_is_on") == "cost" else "price"
        if percent not in known | percents and option.get("cost_is_my_assumption") is not True:
            raise NotGiven(f"margin_percent {tidy(percent)}")
        cost = cost_from_margin(price, percent, basis)
        option = {**option, "unit_cost": str(cost), "margin_percent": float(percent)}
    else:
        return option, known, {}
    return option, known | {cost, Decimal(str(float(cost))), percent}, {
        "margin_percent": tidy(percent), "margin_is_on": basis}


def _option(option, known, percents=frozenset()):
    option, known, from_margin = _cost_from_margin(option, known, percents)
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
    price, cost, packs, extra_each, kept, quantity, once, monthly, discount, wasted, credit, _ = (
        given.get(field) for field in FIELDS)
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
    result = {"name": name, **{field: tidy(value) for field, value in given.items()}, **from_margin}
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
            spent, later = cost * (quantity or 1), total * credit / 100
            waiting, profit = max(spent - (total - later), Decimal(0)), total - spent
            result["own_money_waiting"] = tidy(waiting)
            if profit > 0:
                result["profit_if_paid"] = tidy(profit)
                # Break-even: how often the credit part must really be paid, and what one unpaid sale eats up.
                result["must_be_paid_percent"] = _up(waiting * 100 / later)
                if waiting:
                    result["paid_sales_to_recover_one_unpaid"] = _up(waiting / profit)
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


def evaluate_options(options, known=frozenset(), percents=frozenset()):
    """What each option earns and costs. `known` holds the numbers that the owner or a record gave, and `percents`
    the percentages that the owner said."""
    if not isinstance(options, list) or not 1 <= len(options) <= MAX_ITEMS:
        raise ValueError("invalid_options")
    rows, refused = [], []
    for option in options:  # One wrong option does not spoil the others.
        try:
            rows.append(_option(option, known, percents))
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


def compare_credit(arguments, known, percents=frozenset()):
    """All, half or a quarter of one order on credit. The order's value is never a guess, unlike a price in evaluate_options."""
    amount, _ = _cost(arguments["order_value"], known)
    if not amount or amount not in known:
        raise NotGiven(f"order_value {tidy(amount)}")
    option = {"selling_price": float(amount), "unit_cost": arguments.get("cost_of_goods"),
              **{key: arguments.get(key) for key in ("margin_percent", "margin_is_on", "cost_is_my_assumption")}}
    rows = [_option({**option, "name": f"{share}% on credit", "credit_percent": share}, known, percents) for share in (100, 50, 25)]
    shared = ("margin_percent", "margin_is_on", "profit_if_paid", "you_assumed")
    return {"status": "ok", "missing_fields": [], "order_value": rows[0]["selling_price"],
            **({"cost_of_goods": rows[0]["unit_cost"]} if "unit_cost" in rows[0] else {}),
            **{key: rows[0][key] for key in shared if key in rows[0]},
            "options": [{key: row[key] for key in ("name", "sold_on_credit", "paid_now", "own_money_waiting", "must_be_paid_percent",
                                                   "paid_sales_to_recover_one_unpaid") if key in row} for row in rows]}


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
        found |= {Decimal(n) for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", _plain(row["expression"]))}
    return found
