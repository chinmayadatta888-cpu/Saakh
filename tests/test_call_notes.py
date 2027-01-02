"""After a call: notes, facts and open items, each supported by what the owner really said."""

from datetime import timedelta
import json
from unittest.mock import Mock, patch

from app import agent, call_notes, gemini, memory, store
from test_agent import Scripted, answer, call
from test_persona import PersonaCase


def notes(summary=(), open_items=(), facts=()):
    return call("save_call_notes", {"summary": list(summary), "open_items": list(open_items), "facts": list(facts)})


class NotesCase(PersonaCase):
    def setUp(self):
        super().setUp()
        self.token = self.agree()["browser_token"]
        self.founder = self.persona(self.token)

    def talk(self, *lines, language="en-IN", session_id=None):
        """One call in which the owner says these lines."""
        for text in lines:
            session_id = self.turn(self.token, text, language, session_id=session_id)["session_id"]
        return session_id

    def facts(self):
        return {(fact["kind"], fact.get("name") or fact.get("text")): fact for fact in memory.facts(self.founder)}


class WritingTests(NotesCase):
    def test_a_call_becomes_notes_facts_and_open_items(self):
        session = self.talk("I run a tea stall in Madurai. One cup costs me 6 and I sell it at 15",
                            "Kumar owes me maybe 500. My goal is a second stall by Diwali")
        model = Scripted(notes(
            ["Talked about the tea stall in Madurai and the price of a cup, 15.", "The owner wants a second stall by Diwali."],
            ["Ask Kumar for the 500"],
            [{"kind": "business_type", "text": "tea stall", "confidence": "clear"}, {"kind": "location", "text": "Madurai", "confidence": "clear"},
             {"kind": "product", "name": "cup of tea", "cost": 6, "price": 15, "confidence": "clear"},
             {"kind": "customer_due", "name": "Kumar", "amount": 500, "confidence": "clear"},
             {"kind": "goal", "text": "second stall by Diwali", "confidence": "clear"}]))
        self.assertEqual(call_notes.write(self.founder, session, model), "model")
        facts = self.facts()
        self.assertEqual(facts["product", "cup of tea"]["price"], 15)
        self.assertEqual(facts["business_type", "tea stall"]["source"], "user_said")
        self.assertEqual(facts["customer_due", "Kumar"]["confidence"], "unsure", "the owner said maybe")
        self.assertEqual(facts["goal", "second stall by Diwali"]["said_on"], memory._today().isoformat())
        self.assertEqual(memory.open_items(self.founder), ["Ask Kumar for the 500"])
        self.assertEqual(memory.call_messages(self.founder, session), [], "the words are not kept once there are notes")
        # The next turn is told about it.
        self.turn(self.token, "How can I reach my goal?")
        prompt = json.dumps(self.agent.call_args.args[0]["input"])
        for part in ("second stall by Diwali", "Ask Kumar for the 500", "days_the_owner_has_talked_with_you"):
            self.assertIn(part, prompt)

    def test_nothing_that_the_owner_did_not_say_is_kept(self):
        session = self.talk("I sell tea at 15 a cup", "Should I hire a helper for the evening rush")
        model = Scripted(notes(
            ["The owner asked about a helper for the evening rush.", "They earned ₹9,000 this week.", "Suresh will join as a helper.",
             "சென்னை கடை பற்றி பேசினோம்"],
            ["Decide about the helper", "Use the family savings for the helper", "Pay back 7000"],
            [{"kind": "product", "name": "tea", "cost": 4, "price": 15, "confidence": "clear"},
             {"kind": "location", "text": "Chennai", "confidence": "clear"}, {"kind": "customer_due", "name": "Suresh", "amount": 15, "confidence": "clear"},
             {"kind": "goal", "text": "save 15 from household savings", "confidence": "clear"}, {"kind": "password", "text": "tea"}, "tea"]))
        call_notes.write(self.founder, session, model)
        self.assertEqual(memory.notes(self.founder)[0]["summary"], ["The owner asked about a helper for the evening rush."])
        self.assertEqual(memory.open_items(self.founder), ["Decide about the helper"])
        self.assertEqual(list(self.facts()), [("product", "tea")])
        self.assertNotIn("cost", self.facts()["product", "tea"], "nobody said what it costs")

    def test_telugu_and_tamil_calls(self):
        for language, line, summary, name, english in (
                ("te-IN", "రవి నాకు 500 ఇవ్వాలి, రేపు అడుగుతాను", "రవి 500 ఇవ్వాలి అని చెప్పారు", "రవి", "Ravi"),
                ("ta-IN", "குமார் எனக்கு 700 தரணும், நாளைக்கு கேக்கிறேன்", "குமார் 700 தரணும்னு சொன்னாங்க", "குமார்", "Kumar")):
            with self.subTest(language=language):
                session = self.talk(line, language=language)
                amount = 500 if language == "te-IN" else 700
                self.assertEqual(call_notes.write(self.founder, session, Scripted(notes(
                    [summary], [], [{"kind": "customer_due", "name": english, "amount": amount, "confidence": "clear"}]))), "model")
                self.assertEqual(self.facts()["customer_due", english]["amount"], amount, "the same name in another script")

    def test_a_settled_fact_goes_away(self):
        memory.remember(self.founder, [{"kind": "customer_due", "name": "Kumar", "amount": 500}])
        session = self.talk("Kumar paid me everything yesterday")
        call_notes.write(self.founder, session, Scripted(notes(["Kumar paid everything."], [], [
            {"kind": "customer_due", "name": "Kumar", "confidence": "clear", "settled": True}])))
        self.assertEqual(self.facts(), {})

    def test_without_a_model_the_words_wait_for_the_next_try(self):
        session = self.talk("I want to open a bakery in Salem")
        for broken in (Mock(side_effect=gemini.GeminiError(503, "busy")), Scripted(answer("Here are the notes.")), Scripted(notes(["Nothing 999."]))):
            self.assertEqual(call_notes.write(self.founder, session, broken), "python")
        self.assertEqual(len(memory.notes(self.founder, 9)), 1, "a new try replaces the plain note")
        self.assertIn("bakery in Salem", memory.notes(self.founder)[0]["summary"][0])
        self.assertEqual(call_notes.write(self.founder, session, Scripted(notes(["The owner wants to open a bakery in Salem."]))), "model")
        self.assertEqual([row["made_by"] for row in memory.notes(self.founder, 9)], ["model"])

    def test_words_are_not_kept_for_more_than_a_week(self):
        session = self.talk("I want to open a bakery in Salem")
        later = memory._today() + timedelta(days=8)
        with patch.object(memory, "_today", return_value=later):
            call_notes.write(self.founder, session)
        self.assertEqual(memory.call_messages(self.founder, session), [])

    def test_a_call_about_nothing_costs_nothing(self):
        session = self.talk("Hello", "call me Ravi", "talk shorter", "are you human?")
        model = Mock()
        self.assertEqual(call_notes.write(self.founder, session, model), "nothing")
        model.assert_not_called()
        self.assertEqual(memory.call_messages(self.founder, session), [])

    def test_notes_never_come_back_after_a_wipe(self):
        session = self.talk("I want to open a bakery in Salem")

        def model(payload):
            store.start_fresh(self.founder)  # The owner deletes everything while the notes are being written.
            return notes(["The owner wants a bakery in Salem."], [], [{"kind": "location", "text": "Salem", "confidence": "clear"}])
        self.assertEqual(call_notes.write(self.founder, session, model), "gone")
        for founder in (self.founder, self.persona(self.token)):
            self.assertEqual((memory.notes(founder), memory.facts(founder)), ([], []))


class CallEndTests(NotesCase):
    def end(self, session_id, token=None):
        from app import main
        response = self.http.post("/api/call/end", json={"browser_token": token or self.token, "session_id": session_id})
        for job in list(call_notes._running.values()):
            job.join(10)
        return response

    def test_ending_a_call_writes_its_notes_in_the_background(self):
        from app import main
        session = self.talk("I want to open a bakery in Salem")
        main.app.state.mentor_clients["notes"] = Scripted(notes(["The owner wants to open a bakery in Salem."], ["Find a place in Salem"]))
        stranger = self.agree()["browser_token"]
        self.assertEqual(self.end(session, stranger).status_code, 200)
        self.assertEqual(memory.notes(self.founder), [], "only the persona of the call can end it")
        self.assertEqual(self.end(session).status_code, 200)
        self.assertEqual(memory.open_items(self.founder), ["Find a place in Salem"])
        greeting = self.turn(self.token, "", opening="silence")["reply_text"]
        self.assertIn("Find a place in Salem", greeting)

    def test_a_call_that_was_never_ended_is_noted_when_the_next_one_starts(self):
        self.talk("I want to open a bakery in Salem")
        self.turn(self.token, "", opening="silence")
        self.assertIn("bakery in Salem", memory.notes(self.founder)[0]["summary"][0])

    def test_one_job_at_a_time_for_each_call(self):
        session = self.talk("I want to open a bakery in Salem")
        with patch.dict(call_notes._running, {session: Mock()}):
            self.assertIsNone(call_notes.after_call(self.founder, session, {"notes": Mock()}))

    def test_fakes_never_reach_a_real_model(self):
        self.assertIsNone(call_notes._requester({"agent": Mock()}))


class UsingMemoryTests(NotesCase):
    def reply(self, *answers, state=None, text="What should I do about milk?"):
        model = Scripted(*map(answer, answers))
        return agent.run(self.founder, state or {}, text, "en-IN", client=model)[0]

    def test_a_memory_that_is_not_stored_is_never_claimed(self):
        self.assertEqual(self.reply("Last time you wanted to buy a fridge. Buy less milk.", "Buy less milk this week."),
                         "Buy less milk this week.")
        memory.remember(self.founder, [{"kind": "goal", "text": "buy a fridge"}])
        self.assertEqual(self.reply("Last time you wanted a fridge. Buy less milk this week."),
                         "Last time you wanted a fridge. Buy less milk this week.")
        self.assertNotIn("bakery", self.reply("I remember your plan for the bakery in Salem.", "I don't have that noted, tell me again.",
                                              text="Do you remember my bakery plan?"))

    def test_the_past_is_mentioned_once_in_a_reply(self):
        memory.remember(self.founder, [{"kind": "goal", "text": "buy a fridge"}, {"kind": "decision", "text": "buy less milk"}])
        self.assertEqual(self.reply("Last time you decided on less milk. You told me about the fridge too. Stay with less milk."),
                         "Last time you decided on less milk. Stay with less milk.")

    def test_what_was_just_said_may_be_repeated(self):
        for line in ("As you said, milk spoils by evening.", "You don't owe anyone, so wait a day."):
            self.assertEqual(self.reply(line, text="Milk spoils by evening, what should I do?"), line)

    def test_how_long_ago_something_was_said_is_no_invented_number(self):
        memory.remember(self.founder, [{"kind": "goal", "text": "buy a fridge"}], said_on=(memory._today() - timedelta(days=12)).isoformat())
        self.assertIn("12 days ago", self.reply("You told me about the fridge 12 days ago. Keep that plan."))


if __name__ == "__main__":
    import unittest
    unittest.main()
