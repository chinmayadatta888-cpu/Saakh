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

    def test_tamil_english_code_mix_is_mirrored_and_reverified(self):
        current = "இந்த order-க்கு cash குறைவு. supplier-க்கு advance கேட்கலாமா?"
        reply = "நான் சாக், ஒரு செயற்கை நுண்ணறிவு உதவியாளர். இந்த order-க்கு cash குறைவு ₹5,800. முடிவு உங்களுடையது."
        draft = "வணக்கம், order-க்கு ₹5,800 advance கேட்கலாமா? நன்றி."
        client = FakeRewriter(rewrite_json(reply, draft))
        result = rewriter.rewrite_packet(
            ENGLISH_PACKET, language="ta-IN", tool_results=self.tool_results,
            founder_id=self.founder_id, offline_reply=self.offline,
            user_transcript=current, client=client,
        )
        self.assertEqual(result["rewrite_status"], "verified")
        self.assertEqual(result["spoken_reply"], reply)
        self.assertEqual(result["whatsapp_draft"], draft)
        self.assertIn("order", result["spoken_reply"])
        self.assertTrue(result["verifier_checks"])
        prompt = client.calls[0]["messages"][0]["content"]
        self.assertIn("one or two crisp spoken sentences", prompt)
        self.assertIn("Mirror the founder's emotional energy", prompt)
        payload = json.loads(client.calls[0]["messages"][1]["content"])
        self.assertEqual(payload["current_turn_code_mix"], "ta-en-mixed")
        self.assertEqual(payload["business_loanwords_to_mirror"], ["order", "cash", "supplier", "advance"])

    def test_telugu_english_code_mix_is_mirrored_and_reverified(self):
        current = "ఈ order వల్ల cash gap వస్తుందా? supplier advance అడిగారు."
        reply = "నేను సాఖ్, ఒక కృత్రిమ మేధస్సు సహాయకుడిని. ఈ order వల్ల cash gap ₹5,800 ఉంది. నిర్ణయం మీది."
        draft = "నమస్కారం, order కోసం ₹5,800 advance ఇవ్వగలరా? ధన్యవాదాలు."
        client = FakeRewriter(rewrite_json(reply, draft))
        result = rewriter.rewrite_packet(
            ENGLISH_PACKET, language="te-IN", tool_results=self.tool_results,
            founder_id=self.founder_id, offline_reply="రికార్డుల నుంచి వివరించలేకపోయాను. మళ్లీ చెప్పండి.",
            user_transcript=current, client=client,
        )
        self.assertEqual(result["rewrite_status"], "verified")
        self.assertEqual(result["spoken_reply"], reply)
        self.assertEqual(result["whatsapp_draft"], draft)
        self.assertTrue(result["verifier_checks"])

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
        packets = [
            {
                "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
                "spoken_reply": "வணக்கம், நான் சாக், ஒரு செயற்கை நுண்ணறிவு உதவியாளர். இன்று வணிகத்தில் என்ன நடந்தது?",
            },
            {
                "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "warn",
                "spoken_reply": "பதிவான பண இடைவெளி ₹15800. இந்த விவரங்களைப் பதிவு செய்யலாமா?",
            },
            {
                "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "warn",
                "spoken_reply": "பதிவான பண இடைவெளி ₹15800. முடிவு உங்களுடையது.",
            },
        ]
        planner_client = FakeRewriter(*(json.dumps(packet, ensure_ascii=False) for packet in packets))
        clients = fake_clients(facts=FACTS)
        clients["planner"] = planner_client
        founder = store.get_founder(self.founder_id)

        opened = mentor.converse(founder, text="", language="ta-IN", clients=clients)
        pending = mentor.converse(
            founder, session_id=opened["session_id"],
            text="Today I had a cash gap of 15800", language="ta-IN", clients=clients,
        )
        self.assertEqual(pending["stage"], "CONFIRM")
        saved = mentor.converse(founder, session_id=opened["session_id"],
                                text="ஆம்", language="ta-IN", clients=clients)

        self.assertEqual(saved["rewrite_status"], "direct_native")
        self.assertEqual(saved["language"], "ta-IN")
        self.assertIn("save", saved["timings_ms"])
        tts_call = clients["tts"].text_to_speech.convert.call_args.kwargs
        self.assertEqual(tts_call["language_code"], "ta-IN")
        self.assertIn("பதிவு", tts_call["text"])
        self.assertRegex(tts_call["text"], r"[\u0B80-\u0BFF]")
        self.assertNotRegex(tts_call["text"], r"[\u0C00-\u0C7F]")


if __name__ == "__main__":
    unittest.main()
