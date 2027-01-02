"""The cards: each kind is a query over the persona's own records, answered each time the card is opened.

A private card stores only its kind and its dates. Python counts every number from the entries of those
dates, so a card can never show a figure that the database does not hold. The business card is the one
public kind, and it shows only what the owner approved.
"""

from collections import deque
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import secrets
import time

from app import compute, config, context, memory, secretbox, store
from app.card_text import TEXT, count, dates, day as written_day, rupees

MAX_PER_HOUR = 20
REPEAT_SECONDS = 30  # The same request again within this time, such as after an interruption, is the same card.
MAX_ROWS = 8
MAX_NAME, MAX_ITEMS = 60, 12


class TooMany(RuntimeError):
    """This persona has made MAX_PER_HOUR cards in the last hour."""


def _month_start(day):
    return day.replace(day=1)


def _last_month(day):
    end = _month_start(day) - timedelta(days=1)
    return _month_start(end), end


PERIODS = {
    "today": lambda day: (day, day),
    "yesterday": lambda day: (day - timedelta(days=1), day - timedelta(days=1)),
    "this_week": lambda day: (day - timedelta(days=day.weekday()), day),  # Weeks start on Monday.
    "last_week": lambda day: (day - timedelta(days=day.weekday() + 7), day - timedelta(days=day.weekday() + 1)),
    "this_month": lambda day: (_month_start(day), day),
    "last_month": _last_month,
}


# ---------- the queries ----------

def _sold(founder_id, start, end):
    """The sales of these days that have a quantity and a price, and how many lack one."""
    rows = [row for row in store.list_entries(founder_id, start.isoformat(), end.isoformat()) if row["entry_type"] == "sold"]
    return [row for row in rows if row["quantity"] is not None and row["unit_price"] is not None], compute.window_totals(rows)


def _by(rows, key):
    groups = {}
    for row in rows:
        group = groups.setdefault(key(row), {"quantity": 0, "amount": 0, "label": (row["item"] or "").strip()})
        group["quantity"] += row["quantity"]
        group["amount"] += row["quantity"] * row["unit_price"]
    return groups


def _items(rows):
    return sorted(_by(rows, lambda row: (row["item"] or "").strip().casefold()).values(), key=lambda g: -g["amount"])


def _item_bars(rows, text):
    return [{"label": item["label"] or text["unnamed"], "value": item["amount"], "shown": rupees(item["amount"]),
             "detail": f"× {count(item['quantity'])}"} for item in _items(rows)[:MAX_ROWS]]


def _missing(totals, text):
    return [text["no_price"].format(n=totals["incomplete"])] if totals["incomplete"] else []


def _sales(card, text):
    start, end, language = card["start"], card["end"], card["language"]
    rows, totals = _sold(card["founder_id"], start, end)
    view = {"notes": _missing(totals, text)}
    if not rows:
        return {**view, "empty": text["no_sales"].format(dates=dates(start, end, language))}
    view["hero"] = {"label": text["total_sales"], "value": totals["revenue"], "shown": rupees(totals["revenue"])}
    if start != end:
        days = _by(rows, lambda row: row["entry_date"])
        view["stats"] = [(text["days_recorded"], count(len(days))),
                         (text["daily_average"], rupees(totals["revenue"] / len(days)))]
        every = [start + timedelta(days=n) for n in range((end - start).days + 1)]
        view["columns"] = {"title": text["by_day"], "rows": [
            {"label": written_day(d, language), "value": days.get(d.isoformat(), {}).get("amount", 0),
             "shown": rupees(days[d.isoformat()]["amount"]) if d.isoformat() in days else "–"} for d in every]}
    view["bars"] = {"title": text["by_item" if start == end else "top_items"], "rows": _item_bars(rows, text)}
    return view


def _top_products(card, text):
    rows, totals = _sold(card["founder_id"], card["start"], card["end"])
    view = {"notes": _missing(totals, text)}
    if not rows:
        return {**view, "empty": text["no_sales"].format(dates=dates(card["start"], card["end"], card["language"]))}
    return {**view, "hero": {"label": text["total_sales"], "value": totals["revenue"], "shown": rupees(totals["revenue"])},
            "bars": {"title": text["title_top_products"], "rows": _item_bars(rows, text)}}


def _month_comparison(card, text):
    end, language = card["end"], card["language"]
    last_start, last_end = _last_month(end)
    windows = (("this_month_so_far", _month_start(end), end),
               ("last_month_same_days", last_start, min(last_end, last_start + timedelta(days=end.day - 1))),
               ("last_month_full", last_start, last_end))
    found, bars, notes = {}, [], []
    for key, first, last in windows:
        rows, totals = _sold(card["founder_id"], first, last)
        found[key] = totals["revenue"] if rows else None
        shown = dates(first, last, language)
        bars.append({"label": text[key], "detail": shown, "value": found[key] or 0, "main": key == "this_month_so_far", "bar": key != "last_month_full",
                     "shown": rupees(found[key]) if rows else "–"})
        if not rows:
            notes.append(text["no_sales"].format(dates=shown))
        if key != "last_month_same_days":
            notes += _missing(totals, text)
    if found["this_month_so_far"] is None and found["last_month_full"] is None:
        return {"notes": notes[3:], "empty": text["no_sales"].format(dates=dates(last_start, end, language))}
    view = {"notes": notes, "bars": {"title": None, "rows": bars}}
    now, before = found["this_month_so_far"], found["last_month_same_days"]
    if now is not None:
        view["hero"] = {"label": text["this_month_so_far"], "value": now, "shown": rupees(now)}
        if before:
            percent = round(abs(now - before) / before * 100)
            view["change"] = text["same" if not percent else "up" if now > before else "down"].format(percent=count(percent))
    return view


def _dues(card, text):
    end = card["end"]
    rows = context._dues(store.list_entries(card["founder_id"], None, end.isoformat()), end)
    if not rows:
        return {"empty": text["no_dues"].format(date=written_day(end, card["language"]))}
    rows.sort(key=lambda row: -row["must_pay_us"])
    total = sum(row["must_pay_us"] for row in rows)

    def late(days):
        return text["not_late"] if not days else text["day_late"] if days == 1 else text["days_late"].format(n=count(days))
    return {"hero": {"label": text["total_owed"], "value": total, "shown": rupees(total)},
            "bars": {"title": None, "all": True, "rows": [
                {"label": row["customer"] or text["unnamed"], "detail": late(row["days_overdue"]),
                 "value": row["must_pay_us"], "shown": rupees(row["must_pay_us"])} for row in rows]}}


# kind: (query, the periods it can show, the period when none was asked for)
REGISTRY = {
    "sales": (_sales, tuple(PERIODS), None),
    "top_products": (_top_products, tuple(PERIODS), "this_month"),
    "month_comparison": (_month_comparison, (), None),
    "dues": (_dues, (), None),
    "business": (None, (), None),
}


def title(kind, period, language):
    words = TEXT[language][f"title_{kind}"]
    return words[period] if isinstance(words, dict) else words


def is_sample(founder_id):
    with store.closing(store._connect()) as db:
        return bool(db.execute("SELECT 1 FROM founders f WHERE f.id = ? AND (f.is_demo OR EXISTS (SELECT 1 FROM entries e "
                               "WHERE e.founder_id = f.id AND e.source = ?))", (founder_id, store.SAMPLE_SOURCE)).fetchone())


def view(card):
    """Everything the page shows for one private card, counted now."""
    language, text = card["language"], TEXT[card["language"]]
    shown = {"kind": card["kind"], "title": title(card["kind"], card["period"], language), "language": language,
             "sample": is_sample(card["founder_id"]), "public": False, "expires": written_day(card["expires"], language)}
    if card["kind"] == "business":
        return {**shown, "draft": True, "business": business_draft(card["founder_id"])}
    shown["dates"] = (text["as_of"].format(date=written_day(card["end"], language)) if card["kind"] == "dues"
                      else dates(card["start"] or _last_month(card["end"])[0], card["end"], language))
    return {**shown, **REGISTRY[card["kind"]][0](card, text)}


# ---------- making and finding cards ----------

def _now():
    return datetime.now(timezone.utc)


def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create(founder_id, kind, period, language):
    """Save a card and its message in one transaction, and return the id of the message."""
    _, periods, usual = REGISTRY[kind]
    period = (period or usual) if periods else None
    if periods and period not in periods:
        raise ValueError("period")
    if kind == "business" and (published := business_card(founder_id)):
        return _send(founder_id, language, "business", {"path": f"/b/{published['slug']}"})
    start, end = PERIODS[period](context.today()) if period else (None, context.today())
    token, now = secrets.token_urlsafe(24), _now()  # 192 random bits.
    with store.closing(store._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        same = db.execute(
            "SELECT m.id FROM cards c JOIN messages m ON m.card_id = c.id WHERE c.founder_id = ? AND c.kind = ? AND c.period IS ? "
            "AND c.end_on = ? AND c.language = ? AND c.created_at > ? ORDER BY m.id DESC LIMIT 1",
            (founder_id, kind, period, end.isoformat(), language, (now - timedelta(seconds=REPEAT_SECONDS)).isoformat())).fetchone()
        if same:
            return same[0]
        _check_rate(db, founder_id, now)
        card_id = db.execute(
            "INSERT INTO cards (founder_id, token_hash, kind, period, start_on, end_on, language, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (founder_id, _hash(token), kind, period, start and start.isoformat(), end.isoformat(), language, now.isoformat(),
             (now + timedelta(days=config.CARD_EXPIRY_DAYS)).isoformat())).lastrowid
        return _add_message(db, founder_id, language, "business_draft" if kind == "business" else kind, {
            "path": f"/c/{token}", "title": title(kind, period, language),
            "dates": dates(start or (_last_month(end)[0] if kind == "month_comparison" else None), end, language)}, card_id)


def _check_rate(db, founder_id, now):
    made = db.execute("SELECT COUNT(*) FROM messages WHERE founder_id = ? AND created_at > ?",
                      (founder_id, (now - timedelta(hours=1)).isoformat())).fetchone()[0]
    if made >= MAX_PER_HOUR:
        raise TooMany


def _add_message(db, founder_id, language, kind, content, card_id=None):
    return db.execute(
        "INSERT INTO messages (founder_id, card_id, kind, language, content, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (founder_id, card_id, kind, language, secretbox.seal(founder_id, json.dumps(content, ensure_ascii=False)),
         _now().isoformat())).lastrowid


def _send(founder_id, language, kind, content):
    with store.closing(store._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _check_rate(db, founder_id, _now())
        return _add_message(db, founder_id, language, kind, content)


def find(token):
    """The card with this token, or None. `expired` says whether its time is over."""
    with store.closing(store._connect()) as db:
        row = db.execute("SELECT * FROM cards WHERE token_hash = ?", (_hash(token),)).fetchone()
    if row is None:
        return None
    expires = datetime.fromisoformat(row["expires_at"])
    return {**dict(row), "start": date.fromisoformat(row["start_on"]) if row["start_on"] else None,
            "end": date.fromisoformat(row["end_on"]), "expires": expires.astimezone(store.INDIA_TIME).date(),
            "expired": expires <= _now()}


# ---------- messages ----------

def messages(founder_id, base):
    """The thread in the phone, oldest first. Links are completed here, as the address of the server may change."""
    with store.closing(store._connect()) as db:
        rows = db.execute("SELECT * FROM messages WHERE founder_id = ? ORDER BY id", (founder_id,)).fetchall()
    found = []
    for row in rows:
        content = json.loads(secretbox.unseal(founder_id, row["content"]))
        text = TEXT[row["language"]]
        words = text[{"business": "sms_business", "business_draft": "sms_draft"}.get(row["kind"], "sms")]
        link = base + content["path"]
        name = content.get("title") or text["title_business"]
        found.append({"id": row["id"], "kind": row["kind"], "language": row["language"], "title": name,
                      "preview": ", ".join(filter(None, [name, content.get("dates")])),
                      "text": words.format(title=name, dates=content.get("dates"), link=link), "link": link,
                      "path": content["path"], "created_at": row["created_at"], "unread": row["read_at"] is None})
    return found


def mark_read(founder_id, up_to):
    with store.closing(store._connect()) as db, db:
        db.execute("UPDATE messages SET read_at = ? WHERE founder_id = ? AND id <= ? AND read_at IS NULL",
                   (_now().isoformat(), founder_id, up_to))


# ---------- the public business card ----------

def _products(founder_id):
    """What was sold, the best known first, each with the price of its latest sale."""
    found = {}
    for row in store.list_entries(founder_id):
        if row["entry_type"] == "sold" and (row["item"] or "").strip():
            item = found.setdefault(row["item"].strip().casefold(), {"item": row["item"].strip(), "price": None, "times": 0})
            item["times"] += 1
            if row["unit_price"] is not None:
                item["price"] = row["unit_price"]
    return [{"item": p["item"], "price": p["price"]} for p in sorted(found.values(), key=lambda p: -p["times"])][:MAX_ITEMS]


def business_draft(founder_id):
    """What the card could show. Nothing of it is public before the owner approves it."""
    facts = {fact["kind"]: fact for fact in memory.facts(founder_id)}
    name = memory.preferences(founder_id)["user_name"]
    return {"name": name or (facts.get("business_type") or {}).get("text") or "",
            "area": (facts.get("location") or {}).get("text") or "", "items": _products(founder_id)}


def approve_business(founder_id, language, *, name, area, items):
    """Publish exactly what the owner ticked. Prices are read from the records, never from the request."""
    known = {p["item"].casefold(): p for p in _products(founder_id)}
    chosen = []
    for wanted in items[:MAX_ITEMS]:
        product = known.get(wanted["item"].strip().casefold())
        if product is None:
            raise ValueError("Unknown product.")
        chosen.append({"item": product["item"], "price": product["price"] if wanted["show_price"] else None})
    name, area = (" ".join(value.split())[:MAX_NAME] for value in (name, area))
    if not name and not chosen:
        raise ValueError("Nothing to show.")
    content = json.dumps({"name": name, "area": area, "items": chosen}, ensure_ascii=False)
    with store.closing(store._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO business_cards (founder_id, slug, content, language, approved_at) VALUES (?, ?, ?, ?, ?) "
                   "ON CONFLICT(founder_id) DO UPDATE SET content = excluded.content, language = excluded.language, "
                   "approved_at = excluded.approved_at",
                   (founder_id, secrets.token_urlsafe(12), content, language, _now().isoformat()))
        slug = db.execute("SELECT slug FROM business_cards WHERE founder_id = ?", (founder_id,)).fetchone()[0]
        _add_message(db, founder_id, language, "business", {"path": f"/b/{slug}"})
        return slug


def business_card(founder_id=None, *, slug=None):
    with store.closing(store._connect()) as db:
        row = db.execute("SELECT * FROM business_cards WHERE " + ("slug = ?" if slug else "founder_id = ?"),
                         (slug or founder_id,)).fetchone()
    return {**dict(row), "content": json.loads(row["content"])} if row else None


def unpublish_business(founder_id):
    """Take the public card down. Publishing again makes a new address, so the old one stays dead."""
    with store.closing(store._connect()) as db, db:
        return db.execute("DELETE FROM business_cards WHERE founder_id = ?", (founder_id,)).rowcount == 1


def public_view(row):
    language = row["language"]
    return {"kind": "business", "title": TEXT[language]["title_business"], "language": language, "public": True,
            "sample": is_sample(row["founder_id"]), "business": row["content"]}


# ---------- rate limit ----------

class Limiter:
    """At most `limit` requests from one address in `seconds`. Kept in the memory of this process."""

    def __init__(self, limit, seconds):
        self.limit, self.seconds, self._seen = limit, seconds, {}

    def allow(self, key):
        now = time.monotonic()
        if len(self._seen) > 2000:
            self._seen = {k: times for k, times in self._seen.items() if times and times[-1] > now - self.seconds}
        times = self._seen.setdefault(key, deque())
        while times and times[0] <= now - self.seconds:
            times.popleft()
        if len(times) >= self.limit:
            return False
        times.append(now)
        return True
