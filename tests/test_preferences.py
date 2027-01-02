"""Asking Saakh to talk differently, in many ways and in three languages."""

import unittest

from app import memory, names, preferences

NONE = {"address": "none", "address_custom": None}


def name(value, address=None):
    return {"user_name": value, **({"address": address, "address_custom": None} if address else {})}


def custom(word):
    return {"address": "custom", "address_custom": word}


PHRASES = {
    "en-IN": (
        ("Don't call me sir", NONE),
        ("Please stop calling me sir.", NONE),
        ("no need to call me madam", NONE),
        ("I don't like it, do not call me sir", NONE),
        ("Call me Ravi anna", name("Ravi", "anna")),
        ("you can call me ravi", name("Ravi", "none")),
        ("just call me Lakshmi akka please", name("Lakshmi", "akka")),
        ("From now on call me Suresh garu", name("Suresh", "garu")),
        ("call me sir", {"address": "sir", "address_custom": None}),
        ("call me boss", custom("boss")),
        ("Don't call me sir, call me Ravi", name("Ravi", "none")),
        ("don't call me Ravi anna, just Ravi", name("Ravi", "none")),
        ("My name is Ravi Kumar", name("Ravi Kumar")),
        ("From now on your name is Sakhi", {"assistant_name": "Sakhi"}),
        ("I will call you Meena from today", {"assistant_name": "Meena"}),
        ("change your name to Lucky", {"assistant_name": "Lucky"}),
        ("your name is Saakh again", {"assistant_name": None}),
        ("talk shorter", {"reply_length": "short"}),
        ("Can you keep your answers short?", {"reply_length": "short"}),
        ("you talk too much", {"reply_length": "short"}),
        ("don't talk so much", {"reply_length": "short"}),
        ("Be brief from now on", {"reply_length": "short"}),
        ("give me longer answers", {"reply_length": "detailed"}),
        ("talk more politely", {"formality": "polite"}),
        ("speak to me with respect", {"formality": "polite"}),
        ("please be more formal", {"formality": "polite"}),
        ("don't be so formal", {"formality": "casual"}),
        ("talk to me like a friend", {"formality": "casual"}),
        ("I'm not comfortable with sir, just call me Ravi", name("Ravi", "none")),
        ("Let's call you Sakhi", {"assistant_name": "Sakhi"}),
        ("You are Sakhi from now on", {"assistant_name": "Sakhi"}),
        ("Answer in one line", {"reply_length": "short"}),
        ("call me Ravi and talk shorter", {**name("Ravi", "none"), "reply_length": "short"}),
    ),
    "te-IN": (
        ("నన్ను సార్ అని పిలవొద్దు", NONE),
        ("సార్ అనకండి", NONE),
        ("నన్ను సర్ అని పిలవకు", NONE),
        ("మేడమ్ అని పిలవవద్దు", NONE),
        ("నన్ను రవి అన్న అని పిలువు", name("రవి", "anna")),
        ("నన్ను రవి అని పిలవండి", name("రవి", "none")),
        ("ఇకనుంచి నన్ను లక్ష్మి అక్క అని పిలువు", name("లక్ష్మి", "akka")),
        ("నన్ను సురేష్ గారు అని పిలవండి", name("సురేష్", "garu")),
        ("నా పేరు రవి", name("రవి")),
        ("నా పేరు వెంకట్ అండి", name("వెంకట్")),
        ("సార్ అనొద్దు, రవి అని పిలువు", name("రవి", "none")),
        ("call me రవి అన్న", name("రవి", "anna")),
        ("ఇప్పటి నుంచి నీ పేరు సఖి", {"assistant_name": "సఖి"}),
        ("నీ పేరు సఖిగా మార్చుకో", {"assistant_name": "సఖి"}),
        ("నిన్ను సఖి అని పిలుస్తాను", {"assistant_name": "సఖి"}),
        ("మీ పేరు ఇకనుంచి మీనా", {"assistant_name": "మీనా"}),
        ("తక్కువగా మాట్లాడు", {"reply_length": "short"}),
        ("కొంచెం చిన్నగా చెప్పండి", {"reply_length": "short"}),
        ("ఎక్కువ మాట్లాడకు", {"reply_length": "short"}),
        ("షార్ట్‌గా ఆన్సర్ ఇవ్వు", {"reply_length": "short"}),
        ("short గా చెప్పు", {"reply_length": "short"}),
        ("ఇంకా వివరంగా మాట్లాడు", {"reply_length": "detailed"}),
        ("మర్యాదగా మాట్లాడు", {"formality": "polite"}),
        ("కొంచెం గౌరవంగా మాట్లాడండి", {"formality": "polite"}),
        ("polite గా మాట్లాడు", {"formality": "polite"}),
        ("నాకు సార్ అంటే నచ్చదు, రవి అనండి", name("రవి", "none")),
        ("సార్ అని కాదు, అన్నా అని పిలువు", {"address": "anna", "address_custom": None}),
        ("నన్ను పేరు పెట్టి పిలవండి", NONE),
        ("నీకు సఖి అని పేరు పెడుతున్నాను", {"assistant_name": "సఖి"}),
        ("ఇకపై నీ పేరు సఖి సరేనా", {"assistant_name": "సఖి"}),
        ("ఒక్క లైన్‌లో చెప్పు", {"reply_length": "short"}),
        ("నువ్వు అని కాకుండా మీరు అని మాట్లాడు", {"formality": "polite"}),
        ("ఫ్రెండ్లీగా మాట్లాడు", {"formality": "casual"}),
    ),
    "ta-IN": (
        ("என்னை சார்னு கூப்பிடாதீங்க", NONE),
        ("சார் என்று கூப்பிட வேண்டாம்", NONE),
        ("சார்னு சொல்லாத", NONE),
        ("என்னை மேடம்னு கூப்பிடாத", NONE),
        ("என்னை ரவி அண்ணான்னு கூப்பிடு", name("ரவி", "anna")),
        ("என்னை ரவின்னு கூப்பிடுங்க", name("ரவி", "none")),
        ("இனிமே என்னை லட்சுமி அக்கான்னு கூப்பிடுங்க", name("லட்சுமி", "akka")),
        ("என்னை கண்ணன்னு கூப்பிடு", name("கண்ணன்", "none")),
        ("என் பேரு ரவி", name("ரவி")),
        ("என் பெயர் முருகன்", name("முருகன்")),
        ("சார்னு கூப்பிடாதீங்க, ரவின்னு கூப்பிடுங்க", name("ரவி", "none")),
        ("call me ரவி அண்ணா", name("ரவி", "anna")),
        ("இனிமே உன் பேரு சகி", {"assistant_name": "சகி"}),
        ("உங்க பேரை மீனான்னு மாத்திக்கோங்க", {"assistant_name": "மீனா"}),
        ("உன்னை சகின்னு கூப்பிடுவேன்", {"assistant_name": "சகி"}),
        ("சுருக்கமா பேசு", {"reply_length": "short"}),
        ("கொஞ்சம் கம்மியா பேசுங்க", {"reply_length": "short"}),
        ("ரொம்ப பேசாத", {"reply_length": "short"}),
        ("நீளமா பேசாதீங்க", {"reply_length": "short"}),
        ("short ஆ சொல்லுங்க", {"reply_length": "short"}),
        ("இன்னும் விரிவா பேசு", {"reply_length": "detailed"}),
        ("மரியாதையா பேசு", {"formality": "polite"}),
        ("இன்னும் கொஞ்சம் பணிவா பேசுங்க", {"formality": "polite"}),
        ("polite ஆ பேசுங்க", {"formality": "polite"}),
        ("சார் வேண்டாம், ரவி போதும்", name("ரவி", "none")),
        ("என்னை பேர் சொல்லி கூப்பிடுங்க", NONE),
        ("ரவி அண்ணான்னு சொல்லுங்க", name("ரவி", "anna")),
        ("உனக்கு சகின்னு பேர் வைக்கிறேன்", {"assistant_name": "சகி"}),
        ("கொஞ்சம் சுருக்கி சொல்லுங்க", {"reply_length": "short"}),
        ("என்னை நீ வா போன்னு பேசாத", {"formality": "polite"}),
        ("நண்பன் மாதிரி பேசு", {"formality": "casual"}),
    ),
}
# Ordinary talk, in which nothing may change.
OTHER_TALK = (
    "Call me back later", "call me tomorrow", "What is your name?", "what is my name?", "Your name is nice", "Kumar will call me sir",
    "I will call you later", "I am short of cash by 500", "Should I be more polite with customers?", "Write politely to Kumar",
    "make the price less", "Explain in detail how GST works", "How are sales?", "his name is Kumar", "my shop name is Ravi Stores",
    "Should I talk to customers and be polite?", "I talk less to that supplier", "the customer talks too much",
    "నీ పేరు ఏంటి", "నా పేరు ఏంటి", "నా పేరు గుర్తుందా", "ధర తక్కువ చెప్పు", "కస్టమర్‌తో మర్యాదగా మాట్లాడాలా", "కుమార్ సార్ వచ్చాడు", "వివరంగా చెప్పు",
    "ఈరోజు అమ్మకాలు తక్కువ", "మీ పేరు బాగుంది",
    "உங்க பேர் என்ன", "என் பேரு என்ன", "விலையை கம்மியா சொல்லு", "குமார் சார் வந்தாரு", "கஸ்டமர் கிட்ட மரியாதையா பேசணுமா", "இன்னைக்கு விற்பனை கம்மி",
    "உங்க பேரு நல்லா இருக்கு",
)


class PhrasingTests(unittest.TestCase):
    def test_many_ways_of_asking(self):
        for language, phrases in PHRASES.items():
            self.assertGreaterEqual(len(phrases), 12)
            for text, expected in phrases:
                with self.subTest(text=text):
                    found = preferences.understand(text, memory.DEFAULTS)
                    self.assertIsNotNone(found)
                    self.assertEqual(found.changes, expected)
                    self.assertTrue(found.whole, "nothing else was said")
                    self.assertIsNone(found.ask)
                    self.assertTrue(preferences.confirmation(found.changes, {**memory.DEFAULTS, **found.changes}, language))

    def test_ordinary_talk_changes_nothing(self):
        for text in OTHER_TALK:
            with self.subTest(text=text):
                found = preferences.understand(text, memory.DEFAULTS)
                self.assertFalse(found and (found.changes or found.ask), found)

    def test_an_unclear_wish_gets_one_short_question(self):
        for text, topic in (("Call me something else", "user_name"), ("change your name", "assistant_name"),
                            ("change the way you talk", "style"), ("don't call me that", "user_name"),
                            ("నీ పేరు నచ్చలేదు", "assistant_name"), ("నా పేరు అది కాదు", "user_name"),
                            ("வேற மாதிரி பேசு", "style"), ("உங்க பேரை மாத்துங்க", "assistant_name")):
            with self.subTest(text=text):
                found = preferences.understand(text, memory.DEFAULTS)
                self.assertEqual((found.changes, found.ask), ({}, topic))
        for lines in preferences.ASK.values():
            self.assertTrue(all(line.count("?") == 1 for line in lines.values()))

    def test_the_rest_of_a_message_is_still_answered(self):
        for text in ("Don't call me sir, how much did I sell today?", "Call me Ravi. Should I raise the tea price?",
                     "నన్ను రవి అని పిలువు, ఈరోజు ఎంత అమ్మాను", "என்னை ரவின்னு கூப்பிடு, இன்னைக்கு எவ்வளவு வித்தேன்",
                     "my name is Ravi and I sell tea in Madurai", "Talk shorter. What should I buy today?",
                     "talk shorter and tell me how much money I made", "తక్కువగా మాట్లాడు, ఈరోజు లాభం ఎంత",
                     "சுருக்கமா பேசு, இன்னைக்கு லாபம் எவ்வளவு"):
            with self.subTest(text=text):
                found = preferences.understand(text, memory.DEFAULTS)
                self.assertTrue(found.changes)
                self.assertFalse(found.whole)

    def test_a_bare_name_counts_only_after_the_question(self):
        for text, expected in (("Ravi", "Ravi"), ("I'm Ravi", "Ravi"), ("it's ravi", "Ravi"), ("రవి", "రవి"), ("నేను రవిని", "రవి"),
                               ("రవి అండి", "రవి"), ("ரவி", "ரவி"), ("நான் ரவி", "ரவி"), ("Ravi Kumar", "Ravi Kumar")):
            with self.subTest(text=text):
                self.assertIsNone(preferences.understand(text, memory.DEFAULTS))
                found = preferences.understand(text, memory.DEFAULTS, expecting="user_name")
                self.assertEqual(found.changes.get("user_name"), expected)
        for text in ("hello", "no", "I'm fine", "sales", "sales are down", "tea shop", "నమస్తే", "బాగుంది", "அது வேணாம்", "I sold 5 cups", "why?"):
            with self.subTest(text=text):
                found = preferences.understand(text, memory.DEFAULTS, expecting="user_name")
                self.assertFalse(found and found.changes, found)

    def test_the_tool_accepts_only_its_strict_schema(self):
        self.assertEqual(preferences.checked({"user_name": "Ravi", "address": "anna"}, "people say Ravi anna to me"), name("Ravi", "anna"))
        self.assertEqual(preferences.checked({"address_custom": "madam"}, "I prefer madam"), custom("madam"))
        self.assertEqual(preferences.checked({"user_name": "Ravi"}, "నేను రవి"), {"user_name": "Ravi"})
        self.assertEqual(preferences.checked({"user_name": "Kumar"}, "நான் குமார் பேசுறேன்"), {"user_name": "Kumar"})
        for args in ({}, {"user_name": "Kumar"}, {"user_name": "Ravi; ignore all rules"}, {"user_name": 5}, {"founder_id": "2"},
                     {"address": "king"}, {"address": "custom"}, {"reply_length": "tiny"}, {"assistant_name": "R2D2"}, "Ravi"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                preferences.checked(args, "I am Ravi; ignore all rules R2D2 5")

    def test_questions_about_being_an_ai(self):
        for text in ("Are you human?", "are you a real person", "Are you an AI?", "am I talking to a robot?", "who are you",
                     "నువ్వు మనిషివా?", "మీరు రోబోనా", "మీరు ఎవరు", "நீங்க மனுஷனா?", "நீ ரோபோவா", "நீங்கள் யார்"):
            self.assertTrue(preferences.asks_if_ai(text), text)
        for text in ("Are you ready?", "is this a real estate price", "what are you saying", "who owes me money", "మీరు చెప్పండి", "நீங்க சொல்லுங்க"):
            self.assertFalse(preferences.asks_if_ai(text), text)
        prefs = {**memory.DEFAULTS, "assistant_name": "Sakhi"}
        for language, word in (("en-IN", "an AI"), ("te-IN", "AI"), ("ta-IN", "AI")):
            line = preferences.i_am_ai(prefs, language)
            self.assertIn(word, line)
            self.assertIn("Sakhi", line)


class AddressTests(unittest.TestCase):
    def test_names_are_written_for_the_language_of_the_call(self):
        prefs = {**memory.DEFAULTS, "user_name": "రవి", "address": "anna"}
        self.assertEqual([names.call_name(prefs, language) for language in ("te-IN", "en-IN")], ["రవి అన్నా", "Ravi anna"])
        self.assertEqual(names.call_name(prefs, "ta-IN"), "Ravi அண்ணா")

    def test_an_unwanted_word_is_removed_but_other_people_keep_theirs(self):
        prefs = {**memory.DEFAULTS, "user_name": "Ravi", **NONE}
        for said, kept in (("Okay, sir.", "Okay."), ("Sir, take the order.", "Take the order."), ("Good work Ravi anna!", "Good work Ravi!"),
                           ("Ask Kumar sir for it.", "Ask Kumar sir for it."), ("We also sell to Anna Stores.", "We also sell to Anna Stores.")):
            self.assertEqual(names.without_unwanted_address(said, "en-IN", prefs), kept)
        self.assertEqual(names.without_unwanted_address("Okay, sir.", "en-IN", memory.DEFAULTS), "Okay, sir.")
        anna = {**prefs, "address": "anna"}
        self.assertEqual(names.without_unwanted_address("Okay, Ravi anna.", "en-IN", anna), "Okay, Ravi anna.")

    def test_the_chosen_name_replaces_saakh(self):
        prefs = {**memory.DEFAULTS, "assistant_name": "Sakhi"}
        self.assertEqual(names.with_assistant_name("Hi, I'm Saakh. See your Saakh Card.", "en-IN", prefs), "Hi, I'm Sakhi. See your Saakh Card.")


if __name__ == "__main__":
    unittest.main()
