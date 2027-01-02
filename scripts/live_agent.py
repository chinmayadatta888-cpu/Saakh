"""Run three synthetic text turns with an estimated spend ceiling."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

STORIES = {
    "en": ["Hi, how are you?", "I sold 25 meals at ₹60 each and spent ₹200 on milk.",
           "For a ₹10,000 order, I have ₹500 cash, ₹1,000 coming later, ₹4,300 supplier dues "
           "and ₹3,000 upfront cost. Should I take it?"],
    "ta": ["வணக்கம், எப்படி இருக்கிறீர்கள்?", "இன்று 25 உணவுகள் தலா ₹60க்கு விற்றேன். பாலுக்கு ₹200 செலவு.",
           "₹10,000 ஆர்டர். கையில் ₹500, ₹1,000 தாமதமாக வரும், சப்ளையருக்கு ₹4,300 பாக்கி, "
           "முன்செலவு ₹3,000. ஏற்கலாமா?"],
    "te": ["నమస్కారం, ఎలా ఉన్నారు?", "ఈరోజు 25 భోజనాలు ఒక్కోటి ₹60కి అమ్మాను. పాలకు ₹200 ఖర్చు.",
           "₹10,000 ఆర్డర్. చేతిలో ₹500, ₹1,000 ఆలస్యంగా వస్తుంది, సప్లయర్ బాకీ ₹4,300, "
           "ముందు ఖర్చు ₹3,000. ఈ ఆర్డర్ తీసుకోవచ్చా?"],
}


class BudgetClient:
    """Conservative estimate using published paid rates, including thinking tokens."""
    def __init__(self, request, model, limit=9.5):
        if model not in {"gemini-3.8-flash", "gemini-4-hydrogen"}:
            raise ValueError("The live budget guard has no rate for this model.")
        self.request, self.limit, self.reserved = request, limit, 0.0

    def __call__(self, payload):
        from app.gemini import GeminiError
        # UTF-8 bytes overestimate typical tokens; include schema overhead.
        input_bound = len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) + 1024
        output_bound = payload.get("generation_config", {}).get("max_output_tokens", 1024)
        cost = (input_bound * 150 + output_bound * 750) / 1_000_000
        if self.reserved + cost >= self.limit:
            raise GeminiError(0, "Estimated spend limit reached.")
        self.reserved += cost
        return self.request(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", choices=("te", "ta", "en"), default="te")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    from app import agent, config, gemini, paid, store
    paid.require_live_tests()
    try:
        client = BudgetClient(gemini.request_interaction, config.GEMINI_MODEL)
    except ValueError as exc:
        parser.error(str(exc))
    language = {"te": "te-IN", "ta": "ta-IN", "en": "en-IN"}[args.lang]
    failed = False
    with TemporaryDirectory(prefix="saakh-agent-demo-") as directory:
        with patch.object(store, "DB_PATH", Path(directory) / "synthetic.sqlite"):
            store.init_db()
            founder = store.get_or_create_founder("synthetic-agent", "Synthetic demo · DEMO ONLY", is_demo=True)
            state = {}
            for index, text in enumerate(STORIES[args.lang], 1):
                reply, _, debug, _ = agent.run(founder, state, text, language, client=client)
                state.setdefault("conversation_history", []).extend(
                    [{"role": "user", "content": text}, {"role": "assistant", "content": reply}])
                print(json.dumps({"turn": index, "label": "SIMULATED · DEMO ONLY",
                                  "tools": debug["tools_called"], "path": debug["path"],
                                  "rounds": debug["agent_rounds"], "reason": debug.get("reason"),
                                  "reply": reply}, ensure_ascii=False))
                reason = debug.get("reason") or ""
                if reason.startswith("provider_") or reason in {"budget_limit", "model_incomplete"}:
                    failed = True
                    break
    print(f"Estimated reserved spend: ₹{client.reserved:.4f} (limit ₹9.50).")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
