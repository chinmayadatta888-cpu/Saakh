"""Run one minimal, explicitly requested Gemini function-call probe."""

import argparse
import json
import os

from app.gemini import GeminiError, generation_config, request_interaction


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"))
    parser.add_argument("--run-live", action="store_true")
    args = parser.parse_args()
    if not args.run_live:
        parser.error("Pass --run-live to authorize a paid request.")
    tool = {"type": "function", "name": "probe", "description": "Return the supplied word.",
            "parameters": {"type": "object", "properties": {"word": {"type": "string"}},
                           "required": ["word"]}}
    try:
        result = request_interaction({"model": args.model, "input": "Call probe with word hello.",
                                     "tools": [tool], "store": False,
                                     "generation_config": generation_config(args.model, 512, tool_choice="any")})
        steps = result.get("steps", [])
        calls = [s for s in steps if s.get("type") == "function_call"]
        print("200", json.dumps(calls, ensure_ascii=False)[:200] if calls else
              "No function call returned.")
    except GeminiError as exc:
        if exc.status:
            print(exc.status, exc.body)
        else:
            print(exc.status, exc.category or "local_error", exc.body)


if __name__ == "__main__":
    main()
