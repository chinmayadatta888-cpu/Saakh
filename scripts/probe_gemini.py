"""Run one minimal, explicitly requested Gemini function-call probe."""

import argparse
import json
import os
import time

from app import paid
from app.gemini import GeminiError, check_connectivity, generation_config, request_interaction


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run-live", action="store_true")
    mode.add_argument("--network-check", action="store_true", help="Free HTTPS check without an API key")
    parser.add_argument("--timeout", type=int, default=None, help="Socket timeout in seconds (1–120)")
    args = parser.parse_args()
    if args.timeout is not None and not 1 <= args.timeout <= 120:
        parser.error("--timeout must be between 1 and 120 seconds")
    if args.network_check:
        start = time.monotonic()
        try:
            status = check_connectivity(timeout=args.timeout or 10)
            print(f"HTTPS reached endpoint: HTTP {status} ({time.monotonic() - start:.1f}s). No key sent.")
        except GeminiError as exc:
            print(f"0 {exc.category} {exc.body} ({time.monotonic() - start:.1f}s). No key sent.")
            raise SystemExit(1) from None
        return
    paid.require_live_tests()
    tool = {"type": "function", "name": "probe", "description": "Return the supplied word.",
            "parameters": {"type": "object", "properties": {"word": {"type": "string"}},
                           "required": ["word"]}}
    try:
        result = request_interaction({"model": args.model, "input": "Call probe with word hello.",
                                     "tools": [tool], "store": False,
                                     "generation_config": generation_config(args.model, 512, tool_choice="any")},
                                     timeout=args.timeout or 30)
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
