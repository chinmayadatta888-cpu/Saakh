import base64
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import mentor, rewriter, store
from test_support import FACTS, fake_clients


ENGLISH_PACKET = {
    "cited_facts": [],
    "allowed_missing_claims": [],
    "decision_stance": "warn",
    "spoken_reply": "I am Saakh, an AI assistant. The known cash gap is ₹5,800. You decide whether to use the draft.",
}
ENGLISH_DRAFT = "Hello, could you please send an advance of ₹5,800 for the business order? Thank you."
TAMIL_REPLY = "நான் சாக், ஒரு செயற்கை நுண்ணறிவு உதவியாளர். தெரிந்த பண இடைவெளி ₹5,800. வரைவைப் பயன்படுத்துவது உங்கள் முடிவு."
TAMIL_DRAFT = "வணக்கம், வணிக ஆர்டருக்காக ₹5,800 முன்பணம் அனுப்ப முடியுமா? நன்றி."
TELUGU_REPLY = "నేను సాఖ్, ఒక కృత్రిమ మేధస్సు సహాయకుడిని. తెలిసిన నగదు లోటు ₹5,800. ముసాయిదా వాడాలా వద్దా మీరు నిర్ణయించండి."
TELUGU_DRAFT = "నమస్కారం, వ్యాపార ఆర్డర్ కోసం ₹5,800 ముందస్తు మొత్తం పంపగలరా? ధన్యవాదాలు."


def response(content):
    message = SimpleNamespace(content=content, tool_calls=[])
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeRewriter:
    def __init__(self, *contents):
        self.contents = list(contents)
        self.calls = []

    def complete(self, **kwargs):
        self.calls.append(kwargs)
        if not self.contents:
            raise AssertionError("Unexpected rewrite request")
        return response(self.contents.pop(0))


def rewrite_json(reply, draft):
    return json.dumps({"spoken_reply": reply, "whatsapp_draft": draft}, ensure_ascii=False)


class RewriterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(store, "DB_PATH", Path(temp.name) / "rewrite.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        store.init_db()
        self.founder_id = store.get_or_create_founder("rewrite-founder", "Synthetic shop", is_demo=True)
        self.tool_results = {"draft_message": {"message": ENGLISH_DRAFT}}
        self.offline = "பதிவுகளிலிருந்து இதை விளக்க முடியவில்லை. மீண்டும் சொல்லிப் பாருங்கள்."

    def test_tamil_rewrite_passes_verifier_and_localizes_draft(self):
        client = FakeRewriter(rewrite_json(TAMIL_REPLY, TAMIL_DRAFT))
        result = rewriter.rewrite_packet(
            ENGLISH_PACKET, language="ta-IN", tool_results=self.tool_results,
            founder_id=self.founder_id, offline_reply=self.offline, client=client,
        )
        self.assertEqual(result["rewrite_status"], "verified")
        self.assertEqual(result["spoken_reply"], TAMIL_REPLY)
        self.assertEqual(result["whatsapp_draft"], TAMIL_DRAFT)
        self.assertTrue(result["verifier_checks"])
        self.assertEqual(client.calls[0]["tool_choice"], "none")

    def test_telugu_rewrite_passes_verifier_and_localizes_draft(self):
        client = FakeRewriter(rewrite_json(TELUGU_REPLY, TELUGU_DRAFT))
        result = rewriter.rewrite_packet(
            ENGLISH_PACKET, language="te-IN", tool_results=self.tool_results,
            founder_id=self.founder_id, offline_reply="రికార్డుల నుండి వివరించలేకపోయాను. మళ్లీ చెప్పండి.",
            client=client,
        )
        self.assertEqual(result["rewrite_status"], "verified")
        self.assertEqual(result["spoken_reply"], TELUGU_REPLY)
        self.assertEqual(result["whatsapp_draft"], TELUGU_DRAFT)

    def test_number_hallucination_retries_once_then_uses_local_fallback(self):
        wrong = rewrite_json(
            "நான் சாக், ஒரு செயற்கை நுண்ணறிவு உதவியாளர். பண இடைவெளி ₹5,900. உங்கள் முடிவு.",
            "வணக்கம், ₹5,900 முன்பணம் அனுப்ப முடியுமா? நன்றி.",
        )
        client = FakeRewriter(wrong, wrong)
        result = rewriter.rewrite_packet(
            ENGLISH_PACKET, language="ta-IN", tool_results=self.tool_results,
            founder_id=self.founder_id, offline_reply=self.offline, client=client,
        )
        self.assertEqual(result["rewrite_status"], "fallback")
        self.assertEqual(result["retries"], 1)
        self.assertEqual(len(client.calls), 2)
        self.assertIn("நான் சாக்", result["spoken_reply"])
        self.assertIsNone(result["whatsapp_draft"])

    def test_english_skips_rewrite_and_preserves_existing_text(self):
        client = FakeRewriter()
        result = rewriter.rewrite_packet(
            ENGLISH_PACKET, language="en-IN", tool_results=self.tool_results,
            founder_id=self.founder_id, offline_reply="offline", client=client,
        )
        self.assertEqual(result["rewrite_status"], "skipped_en")
        self.assertEqual(result["spoken_reply"], ENGLISH_PACKET["spoken_reply"])
        self.assertEqual(result["whatsapp_draft"], ENGLISH_DRAFT)
        self.assertEqual(client.calls, [])

    def test_selected_language_is_preserved_into_tts_and_long_number_is_grouped(self):
        packet = dict(ENGLISH_PACKET)
        packet["spoken_reply"] = "I am Saakh, an AI assistant. The known cash gap is ₹15800. You decide what to do."
        planner_client = FakeRewriter(json.dumps(packet))
        native_reply = TAMIL_REPLY.replace("₹5,800", "₹15800")
        rewriter_client = FakeRewriter(rewrite_json(native_reply, None))
        clients = fake_clients(facts=FACTS)
        clients["planner"] = planner_client
        clients["rewriter"] = rewriter_client
        founder = store.get_founder(self.founder_id)

        opened = mentor.converse(founder, text="", language="ta-IN", clients=clients)
        pending = mentor.converse(
            founder, session_id=opened["session_id"],
            text="Today I had a cash gap of 15800", language="ta-IN", clients=clients,
        )
        self.assertEqual(pending["stage"], "CONFIRM")
        saved = mentor.converse(founder, session_id=opened["session_id"],
                                text="ஆம்", language="ta-IN", clients=clients)

        self.assertEqual(saved["rewrite_status"], "verified")
        self.assertEqual(saved["language"], "ta-IN")
        self.assertIn("rewrite", saved["timings_ms"])
        tts_call = clients["tts"].text_to_speech.convert.call_args.kwargs
        self.assertEqual(tts_call["language_code"], "ta-IN")
        self.assertIn("₹15,800", tts_call["text"])
        self.assertRegex(tts_call["text"], r"[\u0B80-\u0BFF]")
        self.assertNotRegex(tts_call["text"], r"[\u0C00-\u0C7F]")


if __name__ == "__main__":
    unittest.main()
