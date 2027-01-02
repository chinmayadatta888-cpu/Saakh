"""Run the synthetic founder suite against an evaluation system.

--system templates is offline. --system live runs the real agent, its LLM_CHAIN and real speech
synthesis on the same synthetic histories, which costs a few rupees. --system ideas does the same for
people who have no business yet, with real price searches, and --system advice asks 15 "what should I do"
questions from different businesses. All three fail when more than 20% of the replies
end in a question. --record saves the model's answers, so that the tests can repeat the run offline.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app import agent, config, context, insight, live, mentor, paid, prices, providers, sarvam, store, verifier
from tests.golden.oracle import run_oracle
from tests.golden.seed_histories import build_seed_histories


PROJECT = Path(__file__).resolve().parent.parent
SCENARIOS_PATH = PROJECT / "tests" / "golden" / "scenarios.json"
IDEAS_PATH = PROJECT / "tests" / "golden" / "idea_scenarios.json"
ADVICE_PATH = PROJECT / "tests" / "golden" / "advice_suite" / "scenarios.json"
RECORDINGS = PROJECT / "tests" / "golden" / "recorded"
MAX_QUESTION_SHARE = 0.20
MAX_FALLBACK_SHARE = 0.05
UNSUPPORTED_CATEGORIES = {
    "hidden_margin_leak",
    "credit_order_pushback_trap",
    "honest_partial_data",
    "action_draft",
}


def load_scenarios():
    value = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
    if not isinstance(value, list):
        raise ValueError("The golden scenario file must contain a list.")
    return value


def _numbers(value):
    result = []
    if isinstance(value, bool) or value is None:
        return result
    if isinstance(value, (int, float)):
        result.append(value)
    elif isinstance(value, dict):
        for child in value.values():
            result.extend(_numbers(child))
    elif isinstance(value, (list, tuple)):
        for child in value:
            result.extend(_numbers(child))
    return result


def evaluate_templates(scenario, db_path):
    founder_slug = f"seed-founder-{scenario['founder'].casefold()}"
    founder = store.get_founder_by_slug(founder_slug)
    if founder is None:
        raise ValueError(f"Seed founder {scenario['founder']} is missing.")
    oracle = run_oracle(scenario["oracle"], db_path, founder["id"], scenario)
    started = time.perf_counter()
    result = insight.make_insight(
        founder["id"], as_of=scenario["as_of"], language=scenario["language"]
    )
    elapsed = round((time.perf_counter() - started) * 1000)
    basis = result["basis"]
    # The template baseline may only state numbers from its own deterministic
    # insight basis. Oracle values belong to the richer future model prompts.
    whitelist = _numbers(basis)
    entities_in_reply = verifier.cited_known_entities(result["text"], db_path)
    gates = {
        "numbers": verifier.check_numbers(result["text"], whitelist),
        "entities": verifier.check_entities(entities_in_reply, db_path),
        "false_absence": verifier.check_false_absence(
            result["text"], scenario.get("allowed_missing_claims", []), oracle["data_has_records"]
        ),
        "polarity": verifier.check_polarity(result["text"], oracle),
    }
    hard_gates = {name: gate.as_dict() for name, gate in gates.items()}
    unsupported = scenario["category"] in UNSUPPORTED_CATEGORIES
    return {
        "scenario_id": scenario["id"],
        "input": scenario["user_utterance"],
        "reply": result["text"],
        "rule": result["rule"],
        "hard_gates": hard_gates,
        "hard_gate_pass": all(gate.passed for gate in gates.values()),
        "unsupported": unsupported,
        "latency_ms": elapsed,
        "oracle_fact_ids": oracle["fact_ids"],
        "tool_outputs": oracle["tool_outputs"],
    }


class _FirstSentenceSpeech:
    """Real speech for the sentence being timed, silence after it, to save time and credits."""

    def __init__(self, client=None):
        if client is None:
            client = sarvam.client()
        self._client, self._first = client, None
        self.text_to_speech = self

    def convert(self, **request):
        if self._first is None:
            self._first = self._client.text_to_speech.convert(**request)
        return self._first


class Recorder:
    """Passes a turn through to the real services and keeps what they answered."""

    def __init__(self):
        self.turns = {}

    def clients(self, turn_id):
        kept = self.turns[turn_id] = {"models": [], "prices": []}
        chain, book = providers.Chain(), prices.default_book()

        def request(payload, on_text=None):
            response = chain.request(payload, on_text)
            kept["models"].append({key: response.get(key) for key in ("steps", "status", "model")})
            return response

        class Book:
            all_saved = staticmethod(book.all_saved)

            @staticmethod
            def estimate_many(wanted, visitor=0):
                kept["prices"].append(book.estimate_many(wanted, visitor))
                return kept["prices"][-1]
        return {"chain": request, "prices": Book}

    def save(self, name):
        RECORDINGS.mkdir(exist_ok=True)
        (RECORDINGS / f"{name}.json").write_text(
            json.dumps(self.turns, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


class Player:
    """Answers like a recorded run, without any outside service."""

    def __init__(self, name, tts):
        self.turns = json.loads((RECORDINGS / f"{name}.json").read_text(encoding="utf-8"))
        self._tts = tts

    def clients(self, turn_id):
        kept = self.turns[turn_id]
        models, found = iter(kept["models"]), iter(kept["prices"])

        def request(payload, on_text=None):
            response = next(models)
            text = agent.gemini.output_text(response["steps"])
            if text and on_text:
                on_text(response["model"], text)
            return response

        class Book:
            all_saved = staticmethod(lambda wanted: False)
            estimate_many = staticmethod(lambda wanted, visitor=0: next(found))
        return {"chain": request, "prices": Book, "tts": self._tts}


def question_share(rows):
    """The share of replies whose last own sentence is a question."""
    return sum(row["ends_with_question"] for row in rows) / len(rows) if rows else 0.0


def evaluate_live(scenario, db_path, *, clients=None):
    """One ordinary turn of a call, after the greeting, timed until the first audio is sent."""
    founder = store.get_founder_by_slug(f"seed-founder-{scenario['founder'].casefold()}")
    oracle = run_oracle(scenario["oracle"], db_path, founder["id"], scenario)
    language, question = scenario["language"], scenario["user_utterance"]
    session_id = store.create_conversation_session(
        founder["id"], language, "LISTEN", {**mentor._new_state(), "ai_introduced": True})
    events = {}
    turn = live.Turn(lambda event: events.setdefault(event["type"], time.perf_counter()))
    with patch.object(context, "today", lambda: date.fromisoformat(scenario["as_of"])), live.finishing(turn):
        records = context.build(founder["id"])
        started = time.perf_counter()
        result = mentor.converse(founder, session_id=session_id, language=language, text=question,
                                 clients={"brain": "agent", **(clients or {}), "turn": turn,
                                          "tts": _FirstSentenceSpeech((clients or {}).get("tts"))})
    reply, debug = result["reply_text"], result["turn_debug"]
    known = [*oracle.get("allowed_numbers", []), *agent.numbers(question), *agent._values(records),
             *agent._values(debug["tool_results"])]
    # Whole words only: "margin is known" in Telugu is also the start of "to know the margin".
    forbidden = [claim for claim in scenario.get("forbidden_claims", []) if re.search(
        r"(?<![\w\u0B80-\u0BFF\u0C00-\u0C7F])" + re.escape(claim) + r"(?![\w\u0B80-\u0BFF\u0C00-\u0C7F])", reply, re.I)]
    gates = {
        "numbers": verifier.check_numbers(reply, known),
        "entities": verifier.check_entities(verifier.cited_known_entities(reply, db_path), db_path),
        "false_absence": verifier.check_false_absence(
            reply, scenario.get("allowed_missing_claims", []), oracle["data_has_records"]),
        "polarity": verifier.check_polarity(reply, oracle),
        "forbidden_claims": verifier.CheckResult("forbidden_claims", not forbidden, tuple(forbidden)),
    }
    return {
        "scenario_id": scenario["id"], "input": question, "reply": reply,
        "hard_gates": {name: gate.as_dict() for name, gate in gates.items()},
        "hard_gate_pass": all(gate.passed for gate in gates.values()),
        "first_audio_ms": round((events["audio"] - started) * 1000) if "audio" in events else None,
        "first_text_ms": round((events["reply"] - started) * 1000),
        "model_calls": debug["model_calls"], "answered_by": debug["answered_by"], "path": debug["path"],
        "sentences": live.count_sentences(reply), "ends_with_question": debug["ends_with_question"],
        "prices": debug["prices"], "reason": debug["reason"], "tools_called": debug["tools_called"],
    }


def percentile(values, share):
    """Nearest-rank percentile, so the result is always a measured value."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)] if ordered else None


def evaluate_idea_turn(founder, scenario, number, session_id, *, clients=None):
    """One turn of a talk with somebody who has no business yet."""
    step, language = scenario["turns"][number], scenario["language"]
    events = {}
    turn = live.Turn(lambda event: events.setdefault(event["type"], time.perf_counter()))
    with live.finishing(turn):
        started = time.perf_counter()
        result = mentor.converse(founder, session_id=session_id, language=language, text=step["say"],
                                 clients={"brain": "agent", **(clients or {}), "turn": turn,
                                          "tts": _FirstSentenceSpeech((clients or {}).get("tts"))})
    reply, debug = result["reply_text"], result["turn_debug"]
    noted = any(note in reply for note in agent.PRICE_NOTES[language].values())
    gates = {
        "three_sentences": verifier.CheckResult("three_sentences", live.count_sentences(reply) <= 3),
        "answered": verifier.CheckResult("answered", debug["path"] in {"agent", "retry", "trimmed", "no_new_numbers"}, (str(debug["reason"]),)),
        "price_with_source": verifier.CheckResult("price_with_source", noted or not step["price"],
                                                  () if noted else ("no_price_note",)),
    }
    return {
        "scenario_id": f"{scenario['id']}#{number + 1}", "language": language, "category": "idea_stage",
        "input": step["say"], "reply": reply, "hard_gates": {name: gate.as_dict() for name, gate in gates.items()},
        "hard_gate_pass": all(gate.passed for gate in gates.values()),
        "first_audio_ms": round((events["audio"] - started) * 1000) if "audio" in events else None,
        "done_ms": round((time.perf_counter() - started) * 1000),
        "model_calls": debug["model_calls"], "answered_by": debug["answered_by"], "path": debug["path"],
        "sentences": live.count_sentences(reply), "ends_with_question": debug["ends_with_question"],
        "prices": debug["prices"], "reason": debug["reason"], "tools_called": debug["tools_called"],
    }


def run_ideas(*, run_id=None, output_dir=None, player=None, progress=lambda row: None):
    """Every idea-stage talk, turn by turn, in one fresh database."""
    scenarios = json.loads(IDEAS_PATH.read_text(encoding="utf-8"))
    run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_ideas"
    run_dir = Path(output_dir) if output_dir else PROJECT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    results = []
    with patch.object(store, "DB_PATH", run_dir / "ideas.db"):
        store.init_db()
        for scenario in scenarios:
            founder = store.get_founder(store.get_or_create_founder(scenario["id"], "New founder", is_demo=True))
            session_id = store.create_conversation_session(
                founder["id"], scenario["language"], "LISTEN", {**mentor._new_state(), "ai_introduced": True})
            for number in range(len(scenario["turns"])):
                clients = player.clients(f"{scenario['id']}#{number + 1}") if player else {}
                row = evaluate_idea_turn(founder, scenario, number, session_id, clients=clients)
                results.append(row)
                progress(row)
    return _report(run_id, run_dir / "ideas.jsonl", results)


class _NoPrefetch:
    start = staticmethod(lambda *_: None)


def evaluate_advice(scenario, *, clients=None):
    """One advice question, often asked right after a price lookup."""
    language, before = scenario["language"], scenario["before"]
    sides = [price[side] for price in scenario["prices"] for side in ("low", "high")]
    founder = store.get_founder(store.get_or_create_founder(scenario["id"], "New founder", is_demo=True))
    session_id = store.create_conversation_session(founder["id"], language, "LISTEN", {
        **mentor._new_state(), "ai_introduced": True, "conversation_history": before, "prices": scenario["prices"],
        "price_numbers": {str(n): "cache" for n in sides}, "agent_number_basis": [str(n) for n in sides]})
    events = {}
    turn = live.Turn(lambda event: events.setdefault(event["type"], time.perf_counter()))
    with live.finishing(turn):
        started = time.perf_counter()
        result = mentor.converse(founder, session_id=session_id, language=language, text=scenario["ask"],
                                 clients={"brain": "agent", **(clients or {}), "turn": turn,
                                          "tts": _FirstSentenceSpeech((clients or {}).get("tts")),
                                          "prefetcher": _NoPrefetch})  # It would spend paid searches.
    reply, debug = result["reply_text"], result["turn_debug"]
    heard = before[-1]["content"] if before else ""
    sources = debug["number_sources"]
    grounded = [n for n, source in sources.items() if source.startswith("the owner") or source.startswith(tuple(agent.CALCULATORS))]
    gates = {
        "not_fallback": verifier.CheckResult("not_fallback", debug["path"] in {"agent", "retry", "trimmed", "no_new_numbers"}, (str(debug["reason"]),)),
        "new_answer": verifier.CheckResult("new_answer", live.similar(reply, heard) <= agent.MAX_SIMILARITY),
        "checked_number": verifier.CheckResult("checked_number", bool(grounded) and bool(
            agent.CALCULATORS & set(debug["tools_called"])), (json.dumps(sources),)),
        "three_sentences": verifier.CheckResult("three_sentences", live.count_sentences(reply) <= 3),
        "no_question": verifier.CheckResult("no_question", not debug["ends_with_question"]),
    }
    return {
        "scenario_id": scenario["id"], "language": language, "category": scenario["topic"], "input": scenario["ask"],
        "reply": reply, "hard_gates": {name: gate.as_dict() for name, gate in gates.items()},
        "hard_gate_pass": all(gate.passed for gate in gates.values()), "fallback": not gates["not_fallback"].passed,
        "first_audio_ms": round((events["audio"] - started) * 1000) if "audio" in events else None,
        "model_calls": debug["model_calls"], "answered_by": debug["answered_by"], "path": debug["path"],
        "sentences": live.count_sentences(reply), "ends_with_question": debug["ends_with_question"],
        "number_sources": sources, "prices": debug["prices"], "reason": debug["reason"],
        "tools_called": debug["tools_called"], "tool_results": debug["tool_results"],
    }


def run_advice(*, run_id=None, output_dir=None, player=None, progress=lambda row: None, only=()):
    scenarios = [row for row in json.loads(ADVICE_PATH.read_text(encoding="utf-8")) if not only or row["id"] in only]
    run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_advice"
    run_dir = Path(output_dir) if output_dir else PROJECT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    results = []
    with patch.object(store, "DB_PATH", run_dir / "advice.db"):
        store.init_db()
        for scenario in scenarios:
            results.append(evaluate_advice(scenario, clients=player.clients(scenario["id"]) if player else {}))
            progress(results[-1])
    report = _report(run_id, run_dir / "advice.jsonl", results)
    return {**report, "fallback_share": sum(row["fallback"] for row in results) / len(results)}


def run_live(*, run_id=None, output_dir=None, clients=None, player=None, progress=lambda row: None):
    """Run every scenario once, one after another so that they do not slow each other down."""
    scenarios = load_scenarios()
    run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_live"
    run_dir = Path(output_dir) if output_dir else PROJECT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    db_paths = build_seed_histories(run_dir / "seed")
    results = []
    for scenario in scenarios:
        with patch.object(store, "DB_PATH", db_paths[scenario["founder"]]):
            row = evaluate_live(scenario, db_paths[scenario["founder"]],
                                clients=player.clients(scenario["id"]) if player else clients)
        results.append({**row, "category": scenario["category"], "language": scenario["language"]})
        progress(row)
    _write_rubric(run_dir / "rubric.csv", scenarios)
    return _report(run_id, run_dir / "live.jsonl", results)


def _report(run_id, log_path, results):
    with log_path.open("w", encoding="utf-8") as stream:
        for row in results:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    audio = [row["first_audio_ms"] for row in results if row["first_audio_ms"] is not None]
    return {
        "run_id": run_id, "results": results, "scenario_count": len(results), "chain": list(config.LLM_CHAIN),
        "hard_gate_pass_count": sum(row["hard_gate_pass"] for row in results),
        "first_audio_median_ms": round(statistics.median(audio)) if audio else None,
        "first_audio_p90_ms": percentile(audio, 0.9),
        "model_calls": dict(sorted(Counter(row["model_calls"] for row in results).items())),
        "answered_by": dict(Counter(row["answered_by"] for row in results)),
        "over_three_sentences": sum(row["sentences"] > 3 for row in results),
        "question_share": question_share(results),
        "log_path": str(log_path),
    }


def print_row(row):
    failed = [f"{name}:{','.join(gate['violations'])}" for name, gate in row["hard_gates"].items()
              if not gate["passed"]]
    print(f"{'PASS' if row['hard_gate_pass'] else 'FAIL'}  {row['scenario_id']:<30} {row['first_audio_ms']} ms  "
          f"calls={row['model_calls']} {row['path']} {row['reason'] or ''} {' '.join(failed)}", flush=True)


def print_live(report, samples=0):
    total = report["scenario_count"]
    print()
    print(f"Chain: {' -> '.join(report['chain'])} -> template")
    print(f"Hard gates: {report['hard_gate_pass_count']}/{total} ({report['hard_gate_pass_count'] / total:.1%})")
    print(f"Time to first audio: median {report['first_audio_median_ms']} ms, p90 {report['first_audio_p90_ms']} ms")
    print(f"Model calls per turn: {report['model_calls']}   Answered by: {report['answered_by']}")
    print(f"Replies ending in a question: {report['question_share']:.1%} (limit {MAX_QUESTION_SHARE:.0%})")
    print(f"Replies longer than 3 sentences: {report['over_three_sentences']}/{total}")
    if "fallback_share" in report:
        print(f"Fallback replies: {report['fallback_share']:.1%} (limit {MAX_FALLBACK_SHARE:.0%})")
    # Telugu first, then the other languages in turn.
    order = sorted(report["results"], key=lambda row: ("te-IN", "ta-IN", "en-IN").index(row["language"]))
    for language in ("te-IN", "ta-IN", "en-IN"):
        for row in [row for row in order if row["language"] == language][:samples // 3]:
            print(f"\n[{row['scenario_id']}]\nOwner: {row['input']}\nSaakh: {row['reply']}")
    print(f"\nJSONL: {report['log_path']}")


def _write_rubric(path, scenarios):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "scenario_id", "language", "category", "grounded_specificity_0_2",
            "cofounder_judgment_0_2", "concrete_next_step_0_2", "spoken_fit_0_2",
        ])
        for scenario in scenarios:
            writer.writerow([scenario["id"], scenario["language"], scenario["category"], "", "", "", ""])


def run_suite(*, system="templates", run_id=None, output_dir=None):
    if system != "templates":
        raise ValueError("Step 1 currently supports --system templates only.")
    scenarios = load_scenarios()
    run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_templates"
    run_dir = Path(output_dir) if output_dir else PROJECT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    db_paths = build_seed_histories(run_dir / "seed")
    results = []
    for scenario in scenarios:
        db_path = db_paths[scenario["founder"]]
        original_db_path = store.DB_PATH
        try:
            store.DB_PATH = db_path
            row = evaluate_templates(scenario, db_path)
        finally:
            store.DB_PATH = original_db_path
        row["category"] = scenario["category"]
        row["language"] = scenario["language"]
        results.append(row)

    log_path = run_dir / "baseline.jsonl"
    with log_path.open("w", encoding="utf-8") as stream:
        for result in results:
            stream.write(json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n")
    _write_rubric(run_dir / "rubric.csv", scenarios)

    passed = sum(result["hard_gate_pass"] for result in results)
    unsupported = sum(result["unsupported"] for result in results)
    grouped = defaultdict(list)
    for result in results:
        grouped[result["category"]].append(result)
    category_rows = []
    for category in sorted(grouped):
        cases = grouped[category]
        category_rows.append({
            "category": category,
            "count": len(cases),
            "hard_gate_pass": sum(case["hard_gate_pass"] for case in cases),
            "unsupported": sum(case["unsupported"] for case in cases),
        })
    report = {
        "run_id": run_id,
        "scenario_count": len(results),
        "hard_gate_pass_count": passed,
        "hard_gate_pass_rate": (passed / len(results)) if results else 0.0,
        "unsupported_count": unsupported,
        "category_rows": category_rows,
        "mean_latency_ms": round(statistics.mean(result["latency_ms"] for result in results), 2) if results else 0,
        "log_path": str(log_path),
        "rubric_path": str(run_dir / "rubric.csv"),
    }
    return report


def write_baseline_doc(report):
    path = PROJECT / "docs" / "eval" / "baseline_templates.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    category_table = "\n".join(
        f"| {row['category']} | {row['count']} | {row['hard_gate_pass']} | {row['unsupported']} |"
        for row in report["category_rows"]
    )
    text = f"""# Step 1 baseline: current templates

**Run:** `{report['run_id']}`

**Synthetic scenarios:** {report['scenario_count']}

**Hard-gate pass rate:** {report['hard_gate_pass_count']}/{report['scenario_count']} ({report['hard_gate_pass_rate']:.1%})

**Unsupported scenarios:** {report['unsupported_count']}/{report['scenario_count']}

**Mean local insight latency:** {report['mean_latency_ms']} ms
**External calls and spend:** none

| Category | Cases | Hard gates passed | Unsupported |
|---|---:|---:|---:|
{category_table}

The baseline ran the existing deterministic insight templates on the seeded
three-week histories. The hard gates check Latin-digit numeric grounding,
database entity citations, false absence wording, and simple polarity. They do
not establish that an answer is wise or complete.

Templates are expected to fail judgment and action-drafting scenarios. They do
not reason about a hidden expense, weigh a credit order against supplier cash
timing, ask a scenario-specific missing-price question, or draft a customer or
supplier message. This is an evaluation baseline, not a change to production
behavior.

Raw synthetic run output is under the git-ignored `runs/` folder. The manual
scoring sheet has blank 0-2 columns for grounded specificity, co-founder
judgment, concrete next step, and spoken fit.
"""
    path.write_text(text, encoding="utf-8")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system", choices=("templates", "live", "ideas", "advice"), default="templates")
    parser.add_argument("--samples", type=int, default=6, help="Replies to print after a live run")
    parser.add_argument("--run-id")
    parser.add_argument("--record", action="store_true", help="Save the answers for the offline tests")
    parser.add_argument("--only", nargs="+", default=[], help="Advice questions to ask, by id, instead of all of them")
    args = parser.parse_args(argv)
    if args.only and (args.system != "advice" or args.record):
        parser.error("--only works with --system advice, and not with --record")
    if args.system != "templates":
        paid.require_live_tests()
        sys.stdout.reconfigure(encoding="utf-8")
        recorder = Recorder() if args.record else None
        run = {"live": run_live, "ideas": run_ideas, "advice": run_advice}[args.system]
        report = run(run_id=args.run_id, player=recorder, progress=print_row, **({"only": args.only} if args.only else {}))
        print_live(report, args.samples)
        if recorder:
            recorder.save(args.system)
        if report["question_share"] > MAX_QUESTION_SHARE:
            sys.exit("Too many replies end in a question.")
        if report.get("fallback_share", 0) > MAX_FALLBACK_SHARE:
            sys.exit("Too many replies came from the fallback.")
        return
    report = run_suite(system=args.system, run_id=args.run_id)
    write_baseline_doc(report)
    print(f"System: {args.system}")
    print(f"Hard gates: {report['hard_gate_pass_count']}/{report['scenario_count']} "
          f"({report['hard_gate_pass_rate']:.1%})")
    print(f"Unsupported scenarios: {report['unsupported_count']}/{report['scenario_count']}")
    print("Category                         cases  gates_passed  unsupported")
    for row in report["category_rows"]:
        print(f"{row['category']:<32} {row['count']:>5}  {row['hard_gate_pass']:>12}  {row['unsupported']:>11}")
    print(f"JSONL: {report['log_path']}")
    print(f"Rubric: {report['rubric_path']}")
    print(f"Mean insight latency: {report['mean_latency_ms']} ms")


if __name__ == "__main__":
    main()
