"""Offline tests for advice: the calculator, where numbers come from, the second try and the fallback."""

from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app import agent, calculator, live, store
from test_agent import Scripted, answer, call

PICKLE = ("It cost me nearly ₹50 to make 1 kg of mango pickles. In my area no one else sells mango pickles. "
          "What should I price my mango pickles? It's a rural area.")
BEFORE = ("Retailers sell mango pickle for roughly ₹82 to ₹190 per kg, with a median around ₹120. "
          "Price yours near that median to stay competitive. " + agent.PRICE_NOTES["en-IN"]["web_search"])
PRICE = {"status": "ok", "missing_fields": [], "item": "mango pickle", "region": "India", "unit": "kg", "low": 82,
         "median": 120, "high": 190, "basis": "cache", "as_of": "2027-01-02", "source_urls": []}
OPTIONS = {"options": [{"name": str(price), "selling_price": price, "unit_cost": 50} for price in (80, 100, 120)]}


class Book:
    all_saved = staticmethod(lambda wanted: True)
    estimate_many = staticmethod(lambda wanted, visitor=0: [PRICE for _ in wanted])


class CalculatorTests(TestCase):
    def test_options_are_worked_out(self):
        for option, expected in (
            ({"selling_price": 100, "unit_cost": 50, "quantity": 20},
             {"margin_per_unit": 50, "margin_percent_of_price": 50, "sales": 2000, "total_cost": 1000, "profit": 1000}),
            ({"selling_price": 400, "unit_cost": 150, "discount_percent": 10, "quantity": 20},
             {"price_after_discount": 360, "margin_per_unit": 210, "quantity_needed_to_earn_the_same": 24}),
            ({"selling_price": 15, "unit_cost": 9, "one_time_cost": 5000}, {"margin_per_unit": 6, "break_even_quantity": 834}),
            ({"selling_price": 40, "unit_cost": 50, "one_time_cost": 100}, {"loss_per_unit": 10, "never_breaks_even": True}),
        ):
            with self.subTest(option=option):
                result = calculator.evaluate_options([option], {Decimal(n) for n in (50, 150, 9, 5000, 100)})["options"][0]
                self.assertEqual({key: result[key] for key in expected}, expected)
        with self.assertRaises(calculator.NotGiven):
            calculator.evaluate_options([{"selling_price": 100, "unit_cost": 37}], {Decimal(50)})
        assumed = calculator.evaluate_options(
            [{"selling_price": 100, "unit_cost": 37, "cost_is_my_assumption": True}], {Decimal(50)})
        self.assertEqual(assumed["options"][0]["you_assumed"], ["unit_cost"])

    def test_mistakes_seen_in_live_runs_are_caught(self):
        known = {Decimal(n) for n in (160, 900, 11000, 70, 50, 2)}
        packet_cost = {"unit_cost": 160, "packs_from_one": 10, "extra_per_unit": 2}
        for wrong in ({"selling_price": 190, **packet_cost}, {"selling_price": 50, "unit_cost": 50},
                      {"name": "₹70", "unit_cost": 50}):
            with self.subTest(wrong=wrong), self.assertRaises(calculator.Mistake):
                calculator.evaluate_options([wrong], known)
        packet = calculator.evaluate_options([{"selling_price": 30, **packet_cost}], known)["options"][0]
        self.assertEqual((packet["cost_of_each"], packet["margin_per_unit"]), (18, 12))
        routes = calculator.evaluate_options([
            {"name": "trader", "selling_price": 14, "quantity": 300},
            {"name": "market", "selling_price": 22, "quantity": 300, "wasted_percent": 10, "one_time_cost": 900}], known)
        self.assertEqual((routes["earns_most"], routes["options"][1]["left_after_known_costs"]), ("market", 5040))
        helper = calculator.evaluate_options([{"monthly_cost": 11000, "kept_per_unit": 70}], known)["options"][0]
        self.assertEqual((helper["break_even_per_month"], helper["break_even_per_week"]), (158, 37))
        mixed = calculator.evaluate_options([{"name": "full", "monthly_cost": 11000, "kept_per_unit": 70},
                                             {"name": "half", "monthly_cost": 5500, "kept_per_unit": 70}], known)
        self.assertEqual(([row["name"] for row in mixed["options"]], len(mixed["left_out"])), (["full"], 1))

    def test_a_bigger_stock_is_not_called_better(self):
        stock = [{"name": str(n), "selling_price": 54, "unit_cost": 46, "quantity": n} for n in (90, 270)]
        self.assertNotIn("earns_most", calculator.evaluate_options(stock, {Decimal(46)}))

    def test_only_plain_arithmetic_is_accepted(self):
        for expression, expected in (("4,000 - 3000", 1000), ("6000 / 30", 200), ("200 * 15%", 30), ("(2 + 3) * 4", 20)):
            self.assertEqual(calculator.evaluate(expression), expected)
        self.assertTrue(calculator.calculate([{"name": "x", "expression": "3 - 5"}])["results"][0]["is_negative"])
        for expression in ("9 ** 9", "__import__('os')", "a + 1", "1 / 0", "True + 1", "'a' * 9", "1" * 200, "", "9e99 * 2",
                           "(lambda: 1)()", "[1][0]"):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                calculator.evaluate(expression)


class AdviceTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = patch.object(store, "DB_PATH", Path(temp.name) / "synthetic.sqlite")
        db.start()
        self.addCleanup(db.stop)
        store.init_db()
        self.founder = store.get_or_create_founder("synthetic-advice", "New founder", is_demo=True)
        self.state = {"conversation_history": [{"role": "user", "content": "What do pickles sell for?"},
                                               {"role": "assistant", "content": BEFORE}],
                      "prices": [{key: PRICE[key] for key in ("item", "region", "unit", "low", "high")}],
                      "price_numbers": {"82": "cache", "190": "cache", "120": "cache"},
                      "agent_number_basis": ["82", "120", "190"]}

    def ask(self, *responses, text=PICKLE, language="en-IN", client=None):
        client = client or Scripted(*responses)
        reply, _, meta, _ = agent.run(self.founder, self.state, text, language, client=client, book=Book)
        return reply, meta, client

    def test_a_suggested_number_may_be_said_once_it_was_calculated(self):
        text = "Charge ₹100 a kg, that leaves you ₹50 on each. This assumes your neighbours like it."
        reply, meta, _ = self.ask(call("evaluate_options", OPTIONS), answer(text))
        self.assertEqual((reply, meta["path"]), (text, "agent"))
        self.assertEqual(meta["number_sources"], {
            "50": "the owner", "100": "evaluate_options (suggested by the model)"})

    def test_an_unchecked_number_gets_one_exact_retry_with_a_free_choice_of_tool(self):
        reply, meta, client = self.ask(answer("Charge ₹100 to ₹130 a kg."), call("evaluate_options", OPTIONS),
                                       answer("Charge ₹100 a kg, half of it stays with you."))
        self.assertEqual((reply, meta["path"]), ("Charge ₹100 a kg, half of it stays with you.", "retry"))
        self.assertIn("These numbers came from nobody: 100,130", json.dumps(client.requests[1], ensure_ascii=False))
        self.assertEqual([request.get("must_use_a_tool") for request in client.requests], [None, True, None])

    def test_the_reported_turn_no_longer_repeats_the_price(self):
        """The model fails twice after a price lookup, as in the call of 2027-01-02."""
        price = call("estimate_price", {"item": "mango pickle", "unit": "kg"})
        reply, meta, _ = self.ask(answer("Charge ₹100."), price, answer("Charge ₹150."))
        self.assertEqual(meta["path"], "tool_summary")
        self.assertTrue(reply.startswith(agent.COULD_NOT["en-IN"][0]))
        self.assertLessEqual(live.similar(reply, BEFORE), 0.8)

    def test_the_fallback_is_never_nearly_the_same_as_the_last_reply(self):
        for language in agent.LANGUAGE_NAMES:
            previous = ""
            for _ in range(4):
                reply = agent._fallback([("estimate_price", PRICE)], language, previous)
                self.assertLessEqual(live.similar(reply, previous), 0.8)
                self.assertFalse(live.is_question(reply))
                previous = reply

    def test_the_fallback_uses_what_was_calculated(self):
        reply, meta, _ = self.ask(call("evaluate_options", OPTIONS), answer("Charge ₹777."), answer("Charge ₹778."))
        self.assertEqual(meta["path"], "tool_summary")
        self.assertIn("₹100 leaves you ₹50", reply)

    def test_sentences_from_the_last_reply_are_not_said_again(self):
        repeated = "Retailers sell mango pickle for roughly ₹82 to ₹190 per kg, with a median around ₹120."
        reply, meta, _ = self.ask(answer(repeated + " Start with a small batch for your neighbours."))
        self.assertEqual((reply, meta["path"]), ("Start with a small batch for your neighbours.", "agent"))
        reply, meta, client = self.ask(answer(repeated), answer("Start small this week."), text="And for me?")
        self.assertEqual(reply, "Start small this week.")

    def test_the_owner_may_ask_to_hear_it_again(self):
        repeated = "Retailers sell mango pickle for roughly ₹82 to ₹190 per kg, with a median around ₹120."
        reply, _, _ = self.ask(answer(repeated), text="Please say that again.")
        self.assertTrue(reply.startswith(repeated))

    def test_the_model_never_sees_or_repeats_the_price_note(self):
        client = Scripted(answer("Start with a small batch. " + agent.PRICE_NOTES["en-IN"]["web_search"]))
        reply, _, _ = self.ask(client=client)
        self.assertEqual(reply, "Start with a small batch.")
        self.assertNotIn("live online prices say", json.dumps(client.requests[0]["input"]))

    def test_a_suggested_number_is_never_taken_as_cash_in_hand(self):
        reply, meta, _ = self.ask(
            call("calculate", {"calculations": [{"name": "x", "expression": "7000 - 1000"}]}),
            call("calculate_cash_gap", {"cash_on_hand": 7000, "expected_inflows": [], "committed_outflows": [],
                                        "order_upfront_cost": 50}), answer("Keep some money aside first."))
        self.assertEqual(meta["tool_results"]["calculate_cash_gap"]["missing_fields"], ["unverified_numbers"])

    def test_a_figure_from_a_prompt_example_is_refused(self):
        wage = {"calculations": [{"name": "pieces", "expression": "9000 / 220"}]}
        result, usable = agent._calculator_tool("calculate", wage, {Decimal(14000), Decimal(220)})
        self.assertEqual((result["status"], usable), ("invalid", set()))
        self.assertIn("9000", result["explanation"])
        result, _ = agent._calculator_tool("calculate", wage, {Decimal(9000), Decimal(220)})
        self.assertEqual(result["results"][0]["result"], 41)

    def test_the_second_try_keeps_its_checked_sentences(self):
        reply, meta, _ = self.ask(
            answer("Charge ₹100."), call("evaluate_options", OPTIONS),
            answer("Charge ₹100 a kg, that leaves ₹50. Others earn 18% more. This assumes your neighbours like it."))
        self.assertEqual(reply, "Charge ₹100 a kg, that leaves ₹50. This assumes your neighbours like it.")
        self.assertEqual((meta["path"], meta["reason"]), ("trimmed", "unsupported_number:18"))

    def test_a_tool_call_written_as_text_is_never_spoken(self):
        reply, meta, client = self.ask(answer('[evaluate_options: {"selling_price": 50}]'),
                                       call("evaluate_options", OPTIONS), answer("Charge ₹100 a kg."))
        self.assertEqual((reply, meta["reason"]), ("Charge ₹100 a kg.", "tool_call_as_text"))
        self.assertNotIn("[evaluate_options", client.requests[0]["system_instruction"])

    def test_a_refused_calculation_must_be_corrected(self):
        wrong = {"options": [{"name": "x", "selling_price": 50, "unit_cost": 50}]}
        _, meta, client = self.ask(call("evaluate_options", wrong), call("evaluate_options", OPTIONS),
                                   answer("Charge ₹100 a kg."))
        self.assertEqual(meta["path"], "agent")
        self.assertEqual([request.get("must_use_a_tool") for request in client.requests], [None, True, None])
        self.assertEqual([len(request["tools"]) for request in client.requests], [len(agent.TOOLS), 2, len(agent.TOOLS)])

    def test_an_option_that_was_left_out_gives_no_numbers(self):
        mixed = {"options": [{"name": "good", "selling_price": 100, "unit_cost": 50},
                             {"name": "bad", "selling_price": 333, "unit_cost": 44}]}
        _, usable = agent._calculator_tool("evaluate_options", mixed, {Decimal(50)})
        self.assertIn(Decimal(100), usable)
        self.assertFalse({Decimal(333), Decimal(44)} & usable)

    def test_after_enough_tools_the_model_has_to_answer(self):
        tool = call("evaluate_options", OPTIONS)
        _, meta, client = self.ask(tool, tool, tool, answer("Charge ₹100 a kg."))
        self.assertEqual(meta["path"], "agent")
        self.assertEqual([request.get("answer_now") for request in client.requests], [None, None, None, True])

    def test_the_fallback_works_for_an_option_without_a_price(self):
        helper = {"options": [{"name": "helper", "monthly_cost": 9000, "kept_per_unit": 300}]}
        reply, meta, _ = self.ask(call("evaluate_options", helper), answer("You need ₹777."), answer("You need ₹778."),
                                  text="A helper wants ₹9,000 a month and I keep ₹300 on each job. Should I hire?")
        self.assertEqual(meta["path"], "tool_summary")
        self.assertIn("₹9,000, ₹300", reply)

    def test_differences_between_options_come_from_python(self):
        rival = calculator.evaluate_options([{"name": "a", "selling_price": 450, "unit_cost": 180},
                                             {"name": "b", "selling_price": 405, "unit_cost": 180}], {Decimal(180)})
        self.assertEqual(rival["differences"][0], {"name": "b against a", "selling_price_lower_by": 45,
                                                   "price_change_percent": 10, "margin_per_unit_lower_by": 45})

    def test_the_second_try_does_not_apologise_or_name_a_tool(self):
        reply, meta, _ = self.ask(
            call("evaluate_options", OPTIONS), answer("Charge ₹777."),
            answer("Sorry about that. I checked with evaluate_options. Charge ₹100 a kg, that leaves ₹50."))
        self.assertEqual((reply, meta["path"]), ("Charge ₹100 a kg, that leaves ₹50.", "retry"))

    def test_a_known_number_in_the_wrong_place_is_caught(self):
        reply, meta, client = self.ask(call("evaluate_options", OPTIONS), answer("Charge ₹80 a kg, that leaves ₹50."),
                                       answer("Charge ₹80 a kg, that leaves ₹30."))
        self.assertEqual((reply, meta["reason"]), ("Charge ₹80 a kg, that leaves ₹30.", "wrong_margin:30,38"))
        for fine in ("Charge ₹100 a kg, that leaves ₹50.", "Charge ₹80, it costs you ₹50.",
                     "₹80 కి అమ్మండి, ₹30 మిగులుతుంది.", "₹80 and ₹100 leave ₹30 and ₹50.",
                     "A 10% discount still keeps ₹40, which is ₹20 less than ₹100."):
            options = calculator.evaluate_options(OPTIONS["options"], {Decimal(50)})["options"]
            self.assertIsNone(agent._wrong_margin(fine, options), fine)

    def test_a_count_the_owner_said_in_words_may_be_said_back(self):
        for text in ("My supplier comes every two weeks.", "సప్లయర్ రెండు వారాలకి వస్తాడు.", "ரெண்டு வாரத்துக்கு ஒருமுறை வருவார்."):
            self.assertIn(Decimal(2), agent.counts(text))
        self.assertNotIn(Decimal(1), agent.counts("He was alone at a shop."))

    def test_a_cost_already_worked_out_for_one_pack_is_accepted(self):
        known = {Decimal(160), Decimal(2)}
        for option in ({"unit_cost": 16, "packs_from_one": 10, "extra_per_unit": 2}, {"unit_cost": 16, "extra_per_unit": 2},
                       {"unit_cost": 18, "packs_from_one": 10, "extra_per_unit": 2},
                       {"unit_cost": 160, "packs_from_one": 10, "extra_per_unit": 2}):
            with self.subTest(option=option):
                row = calculator.evaluate_options([{"selling_price": 25, **option}], known)["options"][0]
                self.assertEqual(row["margin_per_unit"], 7)
        with self.assertRaises(calculator.NotGiven):
            calculator.evaluate_options([{"selling_price": 25, "unit_cost": 17}], known)

    def test_a_recommendation_does_not_end_in_a_question(self):
        reply, meta, _ = self.ask(call("evaluate_options", OPTIONS),
                                  answer("Charge ₹100 a kg, that leaves ₹50. How many can you sell in a week?"))
        self.assertEqual((reply, meta["ends_with_question"]), ("Charge ₹100 a kg, that leaves ₹50.", False))

    def test_credit_terms_are_worked_out(self):
        row = calculator.evaluate_options([{"selling_price": 8000, "unit_cost": 7000, "credit_percent": 50}],
                                          {Decimal(7000)})["options"][0]
        self.assertEqual((row["paid_now"], row["sold_on_credit"], row["own_money_waiting"]), (4000, 4000, 3000))

    def test_raw_json_is_never_spoken(self):
        for text in ("[{\n \"name\": \"x\"}]", "[{", "{\"options\": []}", "\"unit_cost\": 7000, \"cost_is_my_assumption\": false"):
            reply, meta, _ = self.ask(answer(text), call("evaluate_options", OPTIONS), answer("Charge ₹100 a kg."))
            self.assertEqual((reply, meta["path"]), ("Charge ₹100 a kg.", "retry"))

    def test_a_reply_that_ran_on_gets_its_one_retry(self):
        endless = {**answer("[{"), "status": "incomplete"}
        reply, meta, _ = self.ask(endless, call("evaluate_options", OPTIONS), answer("Charge ₹100 a kg."))
        self.assertEqual((reply, meta["path"]), ("Charge ₹100 a kg.", "retry"))
