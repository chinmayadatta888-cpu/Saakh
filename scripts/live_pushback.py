"""Run the synthetic pushback conversation in text mode. Live calls require opt-in."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

STORIES = {
    "te-IN": [
        "నాకు ₹10,000 ఆర్డర్ ఉంది. కస్టమర్ 10 రోజుల్లో చెల్లిస్తారు.",
        "నా వ్యాపారానికి చేతిలో ₹500 ఉంది.",
        "₹1,000 రావాలి, కానీ అది రావడానికి సమయం పడుతుంది.",
        "సప్లయర్ బాకీలు ₹4,300. ఈ ఆర్డర్‌కు ముందుగా ₹3,000 చెల్లించాలి.",
        "ఈ ఆర్డర్ తీసుకోవచ్చా లేదా?",
    ],
    "en-IN": [
        "I have a ₹10,000 order. The customer pays in 10 days.",
        "I have ₹500 business cash on hand.",
        "₹1,000 is expected, but it will take time to arrive.",
        "Supplier dues are ₹4,300. This order needs ₹3,000 upfront.",
        "Should I take the order or not?",
    ],
}


class BudgetClient:
    """Reserve a conservative estimated cost before each provider request."""

    def __init__(self, client, config, limit):
        self.client, self.config, self.limit = client, config, limit
        self.estimated = 0.0

    def reserve(self, amount):
        if self.estimated + amount >= self.limit:
            raise RuntimeError("Estimated spend limit reached.")
        self.estimated += amount

    def structured(self, *, messages):
        # UTF-8 bytes deliberately overestimate typical input token counts.
        input_bound = len(json.dumps(messages, ensure_ascii=False).encode("utf-8"))
        estimate = (input_bound * self.config.LLM_RUPEES_PER_MILLION_INPUT_TOKENS
                    + 512 * self.config.LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS) / 1_000_000
        self.reserve(estimate)
        return self.client.structured(messages=messages)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", action="store_true", help="Enable paid Sarvam text calls")
    parser.add_argument("--tts", action="store_true", help="Also synthesize replies, with a cost reservation")
    parser.add_argument("--language", choices=("te-IN", "en-IN", "all"), default="all")
    args = parser.parse_args()
    if not args.run_live:
        parser.error("Pass --run-live to explicitly enable paid calls.")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

    from app import paid
    paid.require_live_tests()
    from app import config, planner, store, tts, turn_engine, usage

    client = BudgetClient(planner.SarvamPlannerClient(), config, 9.50)
    languages = STORIES if args.language == "all" else [args.language]
    with TemporaryDirectory(prefix="saakh-live-pushback-") as directory:
        with patch.object(store, "DB_PATH", Path(directory) / "synthetic.sqlite"):
            store.init_db()
            for language in languages:
                founder_id = store.get_or_create_founder(
                    "synthetic-live-" + language, "Synthetic demo · DEMO ONLY", is_demo=True
                )
                state, meter = {}, usage.empty_token_usage()
                print(f"\nSIMULATED · Synthetic demo data · DEMO ONLY | {language}")
                for turn, text in enumerate(STORIES[language], 1):
                    reply, _, debug, _ = turn_engine.run_turn(
                        founder_id, state, text, language, {"turn_engine": client}, meter
                    )
                    print(json.dumps({"turn": turn, "text": text, "intent": debug["intent"],
                                      "slots": debug["slots"], "tools": debug.get("tool_results", {}),
                                      "path": debug["path"], "verifier": debug["verifier_result"],
                                      "reason": debug.get("reason"), "reply": reply}, ensure_ascii=False))
                    if args.tts:
                        client.reserve(len(reply) * config.TTS_RUPEES_PER_1000_CHARACTERS / 1000)
                        tts.synthesize(reply, language_code=language)
                print("Text usage:", json.dumps(meter))
    print(f"Conservative estimated spend reserved: ₹{client.estimated:.4f} (limit ₹9.50).")


if __name__ == "__main__":
    main()
