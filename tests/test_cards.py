"""Cards: every number comes from the database, the links are private, and the QR opens the same address."""

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import html
import logging
import os
import re
import unittest
from unittest.mock import patch

from app import agent, card_routes, card_text, card_urls, cards, config, context, main, memory, sample_business, store
from app.i18n import LANGUAGES
from qr_decode import decode
from test_agent import Scripted, answer, call
from test_persona import PersonaCase

TODAY = date(2027, 3, 17)  # A Wednesday.


def sold(item, quantity, price):
    return {"item": item, "quantity": quantity, "unit_price": price}


class CardCase(PersonaCase):
    def setUp(self):
        super().setUp()
        for patcher in (patch.object(context, "today", return_value=TODAY),
                        patch.object(card_routes, "limiter", cards.Limiter(1000, 60)),
                        patch.dict(os.environ, {"PUBLIC_BASE_URL": "http://192.168.1.42:8000"})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.token = self.agree()["browser_token"]
        self.me = self.persona(self.token)

    def save(self, day, founder=None, **facts):
        founder = founder or self.me
        facts = {**{key: [] for key in ("sold", "spent", "owed_to_me", "dues_paid")}, **facts}
        store.save_entries(founder, store.save_turn(founder, "test", "x", "text", facts), facts, day)

    def sql(self, query, *values):
        with closing(store._connect()) as db, db:
            return db.execute(query, values).fetchall()

    def thread(self, token=None):
        return self.http.post("/api/messages", json={"browser_token": token or self.token}).json()

    def send(self, kind, period=None, language="en-IN", founder=None):
        """Make a card and return its message."""
        made = cards.create(founder or self.me, kind, period, language)
        return next(m for m in cards.messages(founder or self.me, "http://192.168.1.42:8000") if m["id"] == made)

    def view(self, kind, period=None, language="en-IN"):
        return cards.view(cards.find(self.send(kind, period, language)["path"][3:]))


class NumberTests(CardCase):
    def setUp(self):
        super().setUp()
        sample_business.load(self.me, "en-IN", today=TODAY)
        self.save("2027-03-16", sold=[sold("Dosa plate", 3, 52.5), sold("Free sample", 2, None)])

    def direct(self, start, end):
        return self.sql("SELECT COALESCE(SUM(quantity * unit_price), 0), COUNT(DISTINCT CASE WHEN unit_price IS NOT NULL THEN entry_date END) "
                        "FROM entries WHERE founder_id = ? AND entry_type = 'sold' AND entry_date BETWEEN ? AND ?", self.me, start, end)[0]

    def test_sales_of_every_period_equal_a_direct_query(self):
        expected = {"today": ("2027-03-17", "2027-03-17"), "yesterday": ("2027-03-16", "2027-03-16"),
                    "this_week": ("2027-03-15", "2027-03-17"), "last_week": ("2027-03-08", "2027-03-14"),
                    "this_month": ("2027-03-01", "2027-03-17"), "last_month": ("2027-02-01", "2027-02-28")}
        self.assertEqual(set(expected), set(cards.PERIODS))
        for period, (start, end) in expected.items():
            with self.subTest(period=period):
                total, days = self.direct(start, end)
                view = self.view("sales", period)
                self.assertGreater(total, 0)
                self.assertAlmostEqual(view["hero"]["value"], total, places=6)
                self.assertEqual(view["hero"]["shown"], card_text.rupees(total))
                self.assertEqual(view["dates"], card_text.dates(date.fromisoformat(start), date.fromisoformat(end), "en-IN"))
                if start != end:
                    self.assertEqual(view["stats"][0][1], str(days))
                    self.assertAlmostEqual(sum(row["value"] for row in view["columns"]["rows"]), total, places=6)
                    self.assertEqual(view["stats"][1][1], card_text.rupees(total / days))

    def test_items_equal_a_direct_query(self):
        rows = self.sql("SELECT item, SUM(quantity), SUM(quantity * unit_price) AS amount FROM entries WHERE founder_id = ? AND "
                        "entry_type = 'sold' AND unit_price IS NOT NULL AND entry_date BETWEEN '2027-03-01' AND '2027-03-17' "
                        "GROUP BY lower(item) ORDER BY amount DESC", self.me)
        shown = self.view("top_products")["bars"]["rows"]
        self.assertEqual([(r["label"], r["detail"], r["shown"]) for r in shown],
                         [(r[0], f"× {card_text.count(r[1])}", card_text.rupees(r[2])) for r in rows])

    def test_a_sale_without_a_price_is_named_and_not_counted(self):
        self.assertIn("not counted here: 1", self.view("sales", "yesterday")["notes"][0])

    def test_month_comparison_equals_direct_queries(self):
        view = self.view("month_comparison")
        totals = [self.direct(*days)[0] for days in (("2027-03-01", "2027-03-17"), ("2027-02-01", "2027-02-17"), ("2027-02-01", "2027-02-28"))]
        self.assertEqual([row["shown"] for row in view["bars"]["rows"]], [card_text.rupees(total) for total in totals])
        percent = round(abs(totals[0] - totals[1]) / totals[1] * 100)
        self.assertIn(f"{percent}% {'more' if totals[0] > totals[1] else 'less'}", view["change"])
        self.assertEqual([row["detail"] for row in view["bars"]["rows"]], ["1–17 Mar 2027", "1–17 Feb 2027", "1–28 Feb 2027"])

    def test_dues_equal_a_direct_query(self):
        self.save("2027-03-15", owed_to_me=[{"person": "Selvi", "amount": 250}])
        rows = self.sql("SELECT person, SUM(CASE entry_type WHEN 'owed_to_me' THEN amount ELSE -amount END) AS due FROM entries "
                        "WHERE founder_id = ? AND entry_type IN ('owed_to_me', 'dues_paid') GROUP BY lower(person) HAVING due > 0 ORDER BY due DESC", self.me)
        view = self.view("dues")
        self.assertEqual([(r["label"], r["value"]) for r in view["bars"]["rows"]], [(r[0], r[1]) for r in rows])
        self.assertEqual(view["hero"]["value"], sum(r[1] for r in rows))
        self.assertEqual(view["dates"], "As of 17 Mar 2027")

    def test_a_card_keeps_its_dates_on_a_later_day(self):
        card = cards.find(self.send("sales", "yesterday")["path"][3:])
        before = cards.view(card)
        with patch.object(context, "today", return_value=TODAY + timedelta(days=9)):
            self.assertEqual(cards.view(card), before)

    def test_sample_data_is_labelled_in_every_language(self):
        for language in LANGUAGES:
            page = self.http.get(self.send("sales", "this_month", language)["path"]).text
            self.assertIn("Sample data", page)
        store.set_card_sharing(self.me, True)  # The older card with totals too.
        self.assertIn("Synthetic demo data", self.http.get(f"/card/{store.get_founder(self.me)['slug']}").text)


class EmptyTests(CardCase):
    def test_no_data_says_so_and_shows_no_number(self):
        for language in LANGUAGES:
            for kind, (_, periods, _usual) in cards.REGISTRY.items():
                for period in periods or (None,):
                    if kind == "business":
                        continue
                    with self.subTest(language=language, kind=kind, period=period):
                        view = self.view(kind, period, language) if len(self.thread()["messages"]) < cards.MAX_PER_HOUR else None
                        if view is None:
                            self.sql("DELETE FROM messages")
                            view = self.view(kind, period, language)
                        self.assertTrue(view["empty"])
                        self.assertFalse({"hero", "bars", "stats", "columns", "change"} & set(view))
                        self.assertNotIn("₹", str(view))
                        self.assertFalse(view["sample"])

    def test_an_empty_day_next_to_a_full_one(self):
        self.save("2027-03-17", sold=[sold("tea", 4, 10)])
        self.assertEqual(self.view("sales", "yesterday")["empty"], "No sales are saved for 16 Mar 2027.")
        self.assertEqual(self.view("sales", "today")["hero"]["shown"], "₹40")
        compared = self.view("month_comparison")
        self.assertEqual([row["shown"] for row in compared["bars"]["rows"]], ["₹40", "–", "–"])
        self.assertNotIn("change", compared)


class PrivacyTests(CardCase):
    def test_tokens_cannot_be_guessed_and_are_not_stored(self):
        with patch.object(cards, "REPEAT_SECONDS", -1):
            tokens = [self.send("sales", "today")["path"][3:] for _ in range(15)]
        self.assertEqual(len(set(tokens)), 15)
        for token in tokens:
            self.assertRegex(token, r"^[\w-]{32}$")  # 32 letters of 6 bits: 192 bits.
        raw = b"".join(path.read_bytes() for path in store.DB_PATH.parent.glob(store.DB_PATH.name + "*"))
        for token in tokens:
            self.assertNotIn(token.encode(), raw)
        self.assertEqual(self.http.get(f"/c/{tokens[0][:-1]}x" if tokens[0][-1] != "x" else f"/c/{tokens[0][:-1]}y").status_code, 404)
        self.assertEqual(self.http.get("/c/1").status_code, 404)

    def test_expiry(self):
        message = self.send("sales", "today")
        made = self.sql("SELECT created_at, expires_at FROM cards")[0]
        self.assertEqual(datetime.fromisoformat(made[1]) - datetime.fromisoformat(made[0]), timedelta(days=config.CARD_EXPIRY_DAYS))
        self.assertEqual(self.http.get(message["path"]).status_code, 200)
        self.sql("UPDATE cards SET expires_at = ?", (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())
        page = self.http.get(message["path"])
        self.assertEqual(page.status_code, 410)
        self.assertIn("expired", page.text)
        for value, days in (("7", 7), ("", 30), ("0", 30), ("x", 30)):
            with patch.dict(os.environ, {"CARD_EXPIRY_DAYS": value}):
                self.assertEqual(config._card_days(), days)

    def test_pages_are_not_indexed_cached_or_listed(self):
        page = self.http.get(self.send("sales", "today")["path"])
        self.assertIn("noindex", page.headers["x-robots-tag"])
        self.assertIn('name="robots" content="noindex', page.text)
        self.assertIn("no-store", page.headers["cache-control"])
        self.assertEqual(page.headers["referrer-policy"], "no-referrer")
        self.assertNotIn("<script", page.text)
        for path in ("/c/", "/c", "/b/", "/b", "/api/cards"):
            self.assertEqual(self.http.get(path).status_code, 404)

    def test_openings_are_rate_limited(self):
        path = self.send("sales", "today")["path"]
        with patch.object(card_routes, "limiter", cards.Limiter(3, 60)):
            self.assertEqual([self.http.get(p).status_code for p in (path, "/c/wrong", "/b/wrong", path)], [200, 404, 404, 429])
        limiter = cards.Limiter(1, 60)
        with patch.object(cards.time, "monotonic", side_effect=[0, 59, 61]):
            self.assertEqual([limiter.allow("a") for _ in range(3)], [True, False, True])

    def test_making_cards_is_limited(self):
        with patch.object(cards, "REPEAT_SECONDS", -1):
            for _ in range(cards.MAX_PER_HOUR):
                cards.create(self.me, "dues", None, "en-IN")
            with self.assertRaises(cards.TooMany):
                cards.create(self.me, "dues", None, "en-IN")

    def test_one_persona_never_sees_another(self):
        other = self.agree()["browser_token"]
        self.save("2027-03-17", sold=[sold("SecretDish", 4, 10)])
        self.send("sales", "today")
        self.assertEqual(self.thread(other)["messages"], [])
        self.assertEqual(self.view("sales", "today")["hero"]["value"], 40)
        theirs = self.send("sales", "today", founder=self.persona(other))
        self.assertNotIn("SecretDish", self.http.get(theirs["path"]).text)
        self.http.post("/api/messages/read", json={"browser_token": other, "up_to": 10 ** 6})
        self.assertEqual(self.thread()["unread"], 1)
        self.assertEqual(self.http.post("/api/messages", json={"browser_token": "x" * 40}).status_code, 428)

    def test_deleting_the_persona_deletes_cards_and_messages(self):
        other = self.agree()["browser_token"]
        self.send("sales", "today", founder=self.persona(other))
        sample_business.load(self.me, "en-IN", today=TODAY)
        path = self.send("sales", "today")["path"]
        slug = cards.approve_business(self.me, "en-IN", name="Shop", area="", items=[])
        held = self.rows(self.me)
        for table in ("cards", "messages", "business_cards"):
            self.assertTrue(held[table], table)
        self.http.post("/api/delete-my-data", json={"browser_token": self.token})
        self.assertEqual(sum(self.rows(self.me).values()), 0)
        self.assertEqual([self.http.get(p).status_code for p in (path, f"/b/{slug}")], [404, 404])
        self.assertEqual(len(self.thread(other)["messages"]), 1)

    def test_deletion_is_one_transaction(self):
        self.send("sales", "today")
        before = self.rows(self.me)
        with patch.object(store, "PERSONAL_TABLES", (*store.PERSONAL_TABLES, "no_such_table")):
            with self.assertRaises(Exception):
                store.start_fresh(self.me)
        self.assertEqual(self.rows(self.me), before)

    def test_the_access_log_hides_the_link(self):
        record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', ("1.2.3.4:5", "GET", "/c/abcDEF?x=1", "1.1", 200), None)
        for log_filter in logging.getLogger("uvicorn.access").filters:
            log_filter.filter(record)
        self.assertNotIn("abcDEF", record.getMessage())
        self.assertIn("/c/***", record.getMessage())


class BusinessCardTests(CardCase):
    def post(self, path, **body):
        return self.http.post(path, json={"browser_token": self.token, **body})

    def test_only_what_was_approved_is_public(self):
        self.save("2027-03-10", sold=[sold("Idli", 10, 30), sold("Secret thali", 1, 99)])
        self.save("2027-03-12", sold=[sold("Idli", 10, 35), sold("Vada", 5, 12)], owed_to_me=[{"person": "Kumar", "amount": 500}])
        memory.save_preferences(self.me, {"user_name": "Priya"})
        memory.remember(self.me, [{"kind": "location", "text": "Salem"}])
        draft = self.send("business")
        page = self.http.get(draft["path"]).text
        self.assertIn("Only you can see this", page)
        self.assertIsNone(self.post("/api/business-card").json()["published"])
        state = self.post("/api/business-card/approve", name="Priya Tiffin", area="", items=[
            {"item": "Idli", "show_price": True}, {"item": "Vada", "show_price": False}]).json()
        page = self.http.get(state["path"]).text
        for shown in ("Priya Tiffin", "Idli", "₹35", "Vada", "Ask for price", "Public"):
            self.assertIn(shown, page)
        for hidden in ("Secret thali", "Salem", "₹12", "Kumar", "500", "Private"):
            self.assertNotIn(hidden, page)
        self.assertNotIn(store.get_founder(self.me)["slug"], state["path"])
        self.save("2027-03-16", sold=[sold("Idli", 1, 77)])  # A new price is not public until it is approved.
        self.assertNotIn("77", self.http.get(state["path"]).text)
        self.assertEqual(self.send("business")["path"], state["path"])
        self.post("/api/business-card/stop")
        self.assertEqual(self.http.get(state["path"]).status_code, 404)

    def test_a_price_that_is_not_recorded_cannot_be_published(self):
        for body in ({"items": [{"item": "Gold", "show_price": True}]}, {}):
            self.assertEqual(self.post("/api/business-card/approve", **body).status_code, 400)

    def test_words_on_the_card_are_escaped(self):
        state = self.post("/api/business-card/approve", name="<script>alert(1)</script>").json()
        self.assertNotIn("<script", self.http.get(state["path"]).text)


class AddressTests(CardCase):
    def test_the_qr_holds_the_address_of_the_card(self):
        public = f"/b/{cards.approve_business(self.me, 'en-IN', name='Shop', area='', items=[])}"
        private = self.send("sales", "today")["path"]
        for base in ("http://192.168.1.42:8000", "https://cards.example.org/saakh"):
            with patch.dict(os.environ, {"PUBLIC_BASE_URL": base}):
                for path in (public, private):
                    page = self.http.get(path).text
                    self.assertEqual(decode(page), base + path)
                    self.assertIn(html.escape(base + path), page)
                    self.assertNotIn("phone cannot open", page)
                self.assertEqual(self.thread()["messages"][-1]["link"], base + private)

    def test_the_address_is_chosen_in_order_and_localhost_is_never_silent(self):
        private = self.send("sales", "today")["path"]
        for configured, lan, answers, expected in (
                ("", "192.168.1.7", True, ("http://192.168.1.7:8000", False)),
                ("", "192.168.1.7", False, ("http://192.168.1.7:8000", True)),
                ("", None, False, ("http://localhost:8000", True)),
                ("not a url", "192.168.1.7", True, ("http://192.168.1.7:8000", False)),
                ("http://localhost:8000", "192.168.1.7", True, ("http://localhost:8000", True)),
                ("http://127.0.0.1:8000", "192.168.1.7", True, ("http://127.0.0.1:8000", True))):
            lookup = {"return_value": lan} if lan else {"side_effect": RuntimeError("none")}
            with self.subTest(configured=configured, answers=answers), patch.dict(os.environ, {"PUBLIC_BASE_URL": configured}), \
                    patch.object(card_urls, "lan_address", **lookup), patch.object(card_urls, "reachable", return_value=answers):
                self.assertEqual(card_urls.address(8000), expected)
                page = self.http.get(private).text
                self.assertEqual(decode(page), expected[0] + private)
                self.assertEqual("phone cannot open" in page, expected[1])
                self.assertEqual(self.thread()["local_only"], expected[1])

    def test_the_port_is_read_from_the_command_line(self):
        for args, port in ((["u", "--port", "9001"], 9001), (["u", "--port=9002"], 9002), (["u"], 8000), (["u", "--port"], 8000)):
            with patch.object(card_urls.sys, "argv", args), patch.dict(os.environ, {"UVICORN_PORT": ""}):
                self.assertEqual(card_urls.server_port(), port)


class MessageTests(CardCase):
    def test_unread_count_and_history(self):
        self.send("sales", "today"), self.send("dues")
        thread = self.thread()
        self.assertEqual((thread["unread"], [m["title"] for m in thread["messages"]]), (2, ["Today's sales", "Money owed to you"]))
        self.http.post("/api/messages/read", json={"browser_token": self.token, "up_to": thread["messages"][0]["id"]})
        self.assertEqual([m["unread"] for m in self.thread()["messages"]], [False, True])

    def test_the_text_is_in_the_session_language_with_title_and_link(self):
        for language, title in (("en-IN", "Yesterday's sales"), ("te-IN", "నిన్నటి అమ్మకాలు"), ("ta-IN", "நேற்றைய விற்பனை")):
            message = self.send("sales", "yesterday", language)
            self.assertIn(title, message["text"])
            self.assertIn(message["link"], message["text"])
            self.assertIn(title, html.unescape(self.http.get(message["path"]).text))

    def test_every_language_has_every_text(self):
        for language in LANGUAGES:
            self.assertEqual(set(card_text.TEXT[language]), set(card_text.TEXT["en-IN"]))
            self.assertEqual(len(card_text.MONTHS[language]), 12)
            for key, text in card_text.TEXT[language].items():
                if isinstance(text, str):
                    self.assertEqual(sorted(re.findall(r"{\w+}", text)), sorted(re.findall(r"{\w+}", card_text.TEXT["en-IN"][key])), key)

    def test_indian_grouping(self):
        self.assertEqual([card_text.rupees(n) for n in (0, 999, 1000, 123456.5, 12345678, 0.1 + 0.2)],
                         ["₹0", "₹999", "₹1,000", "₹1,23,456.5", "₹1,23,45,678", "₹0.3"])


class SampleTests(CardCase):
    def test_it_fills_an_empty_persona_once_and_covers_both_months(self):
        loaded = lambda: self.http.post("/api/sample-business", json={"browser_token": self.token}).json()["loaded"]
        self.assertEqual([loaded(), loaded()], [True, False])
        days = [row[0] for row in self.sql("SELECT DISTINCT entry_date FROM entries WHERE founder_id = ? ORDER BY 1", self.me)]
        self.assertEqual((days[0], days[-1], len(days)), ("2027-02-01", "2027-03-17", 45))
        self.assertFalse(memory.has_met(self.me))  # Saakh must still introduce itself as an AI.

    def test_real_records_are_never_mixed_with_it(self):
        self.save("2027-03-17", sold=[sold("tea", 4, 10)])
        self.assertFalse(sample_business.load(self.me, "en-IN", today=TODAY))
        self.assertEqual(len(store.list_entries(self.me)), 1)
        self.assertFalse(cards.is_sample(self.me))


class VoiceTests(CardCase):
    REQUESTS = (
        ("en-IN", "Send me yesterday's sales", {"kind": "sales", "period": "yesterday"}),
        ("en-IN", "give me a paper of last month", {"kind": "sales", "period": "last_month"}),
        ("en-IN", "compare this month with last", {"kind": "month_comparison"}),
        ("en-IN", "who all have to pay me, put it on my phone", {"kind": "dues"}),
        ("te-IN", "నిన్నటి అమ్మకాలు నాకు పంపు", {"kind": "sales", "period": "yesterday"}),
        ("te-IN", "పోయిన నెల లెక్క కాగితం ఇవ్వు", {"kind": "sales", "period": "last_month"}),
        ("te-IN", "ఈ నెలని పోయిన నెలతో పోల్చి చూపించు", {"kind": "month_comparison"}),
        ("ta-IN", "நேத்து விற்பனையை எனக்கு அனுப்பு", {"kind": "sales", "period": "yesterday"}),
        ("ta-IN", "போன மாச கணக்கு பேப்பர் குடு", {"kind": "sales", "period": "last_month"}),
        ("ta-IN", "இந்த மாசத்தை போன மாசத்தோட ஒப்பிட்டுக் காட்டு", {"kind": "month_comparison"}),
    )

    def setUp(self):
        super().setUp()
        memory.add_to_call(self.me, self.turn(self.token, "hello there friend")["session_id"], "en-IN", "hi", "hello")
        self.agent.reset_mock()

    def script(self, *responses):
        client = Scripted(*responses)
        main.app.state.mentor_clients["agent"] = client
        return client

    def test_requests_in_three_languages(self):
        for language, words, args in self.REQUESTS:
            with self.subTest(words=words):
                client = self.script(call("create_card", args))
                done = self.turn(self.token, words, language)
                self.assertEqual(done["reply_text"], card_text.TEXT[language]["sent"])
                self.assertNotIn("?", done["reply_text"])
                self.assertEqual(len(client.requests), 1)  # No second model call, so the answer is quick.
                message = self.thread()["messages"][-1]
                self.assertEqual((message["id"], message["kind"], message["language"]), (done["card_message"], args["kind"], language))
                self.assertEqual(self.http.get(message["path"]).status_code, 200)

    def test_the_tool_is_strict_and_the_model_gets_the_meaning_to_choose_by(self):
        tool = next(t for t in agent.TOOLS if t["name"] == "create_card")
        self.assertFalse(tool["parameters"]["additionalProperties"])
        self.assertEqual(set(tool["parameters"]["properties"]["kind"]["enum"]), set(cards.REGISTRY))
        self.assertEqual(set(tool["parameters"]["properties"]["period"]["enum"]), set(cards.PERIODS))

    def test_an_unclear_request_gets_one_short_question(self):
        for language in LANGUAGES:
            for args in ({"kind": "sales"}, {"kind": "sales", "period": "1999"}, {"kind": "report"}):
                self.script(call("create_card", args))
                done = self.turn(self.token, "send it", language)
                self.assertEqual(done["reply_text"].count("?"), 1)
                self.assertNotIn("card_message", done)
        self.assertEqual(self.thread()["messages"], [])

    def test_a_second_question_in_the_same_message_is_answered(self):
        client = self.script(call("create_card", {"kind": "dues", "also_asked": True}), answer("It is on your phone. Keep the stock small this week."))
        done = self.turn(self.token, "Send me the dues, and should I buy more stock?")
        self.assertIn("Keep the stock small", done["reply_text"])
        self.assertIn("It is on your phone", done["reply_text"])
        self.assertEqual(len(client.requests), 2)

    def test_it_never_claims_to_have_sent_what_it_did_not(self):
        for language, claim in (("en-IN", "I have sent it to your phone."), ("te-IN", "మీ ఫోన్‌కి పంపించాను."), ("ta-IN", "உங்க போனுக்கு அனுப்பிட்டேன்.")):
            client = self.script(answer(claim), call("create_card", {"kind": "dues"}))
            done = self.turn(self.token, "send me the dues", language)
            self.assertEqual(len(client.requests), 2)
            self.assertTrue(client.requests[1].get("must_use_a_tool"))
            self.assertIn("card_message", done)
            self.sql("UPDATE cards SET created_at = '2000-01-01'")

    def test_a_repeated_request_after_an_interruption_is_one_card(self):
        for _ in range(2):
            self.script(call("create_card", {"kind": "dues"}))
            self.turn(self.token, "send me the dues")
        self.assertEqual(len(self.thread()["messages"]), 1)

    def test_too_many_cards_are_refused_in_words(self):
        with patch.object(cards, "MAX_PER_HOUR", 0):
            self.script(call("create_card", {"kind": "dues"}))
            self.assertEqual(self.turn(self.token, "send me the dues")["reply_text"], card_text.TEXT["en-IN"]["too_many"])

    def test_no_link_reaches_the_model_or_the_log(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            client = self.script(call("create_card", {"kind": "dues", "also_asked": True}), answer("Keep the stock small this week."))
            self.turn(self.token, "Send me the dues, and should I buy more stock?")
        token = self.thread()["messages"][-1]["path"][3:]
        self.assertNotIn(token, str(client.requests))
        self.assertNotIn(token, "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
