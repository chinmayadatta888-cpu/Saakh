"""Measure five live synthetic end-to-end turns without storing the audio."""

from __future__ import annotations

import argparse
import math
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

# Do not load the developer's .env. This script accepts runtime keys only from
# the PowerShell process environment.
os.environ["PYTHON_DOTENV_DISABLED"] = "1"


PROJECT = Path(__file__).resolve().parent.parent


def _safe_audio_path(value):
    root = (PROJECT / "samples" / "synthetic").resolve()
    candidate = Path(value).resolve(strict=True)
    if root not in candidate.parents or not candidate.is_file():
        raise ValueError("Use an existing synthetic audio file inside samples/synthetic/.")
    return candidate


def _summary(values):
    return {
        "min": round(min(values), 2),
        "median": round(statistics.median(values), 2),
        "max": round(max(values), 2),
    }


def run_measurement(audio, *, n=5, language="ta-IN", mode="codemix", budget_inr=9.50):
    if os.environ.get("RUN_LIVE") != "1":
        raise RuntimeError("Set RUN_LIVE=1 to enable live service calls.")
    if not os.environ.get("SARVAM_API_KEY"):
        raise RuntimeError("SARVAM_API_KEY must be set in this PowerShell process.")
    if n < 1 or n > 5:
        raise ValueError("N must be between 1 and 5 to keep this check under the spend cap.")
    audio_path = _safe_audio_path(audio)

    from app import pipeline, store
    from app.config import (
        LLM_RUPEES_PER_MILLION_INPUT_TOKENS,
        LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS,
        STT_RUPEES_PER_MINUTE,
        TTS_MINIMUM_CHARGE_INR,
        TTS_RUPEES_PER_1000_CHARACTERS,
    )

    duration = pipeline.audio_duration_seconds(audio_path)
    if duration <= 0 or duration > 30:
        raise ValueError("The synthetic clip must be longer than zero and no more than 30 seconds.")
    stt_reserve = duration / 60 * STT_RUPEES_PER_MINUTE
    # Reserve a deliberately generous extraction allowance before any request.
    extraction_reserve = (20_000 * LLM_RUPEES_PER_MILLION_INPUT_TOKENS
                         + 10_000 * LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS) / 1_000_000
    reserve_per_turn = stt_reserve + extraction_reserve

    rows = []
    estimated_total = 0.0
    with tempfile.TemporaryDirectory(prefix="saakh_latency_") as temporary:
        db_path = Path(temporary) / "synthetic_latency.db"
        with patch.object(store, "DB_PATH", db_path):
            store.init_db()
            founder_id = store.get_or_create_founder(
                "synthetic-latency-founder", "Synthetic latency check", is_demo=True
            )
            for index in range(n):
                if estimated_total + reserve_per_turn + TTS_MINIMUM_CHARGE_INR > budget_inr:
                    raise RuntimeError("Budget guard stopped before the next live turn.")
                turn_usage = {"input_tokens": 0, "output_tokens": 0}
                stage_extra_cost = {"stt": stt_reserve, "extract": extraction_reserve}
                original_extract = pipeline.extract.extract_with_usage

                def tracked_extract(*args, **kwargs):
                    facts, usage = original_extract(*args, **kwargs)
                    turn_usage["input_tokens"] += int(usage.get("input_tokens", 0))
                    turn_usage["output_tokens"] += int(usage.get("output_tokens", 0))
                    return facts, usage

                original_synthesize = pipeline.tts.synthesize

                def budgeted_synthesize(text, *args, **kwargs):
                    chunks = max(1, math.ceil(len(text) / 2500))
                    projected_tts = max(
                        chunks * TTS_MINIMUM_CHARGE_INR,
                        len(text) / 1000 * TTS_RUPEES_PER_1000_CHARACTERS,
                    )
                    input_estimate = (turn_usage["input_tokens"] * LLM_RUPEES_PER_MILLION_INPUT_TOKENS) / 1_000_000
                    output_estimate = (turn_usage["output_tokens"] * LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS) / 1_000_000
                    projected_total = estimated_total + stage_extra_cost["stt"] + input_estimate + output_estimate + projected_tts
                    if projected_total > budget_inr:
                        raise RuntimeError(
                            f"Budget guard stopped before TTS; projected total is ₹{projected_total:.4f}."
                        )
                    return original_synthesize(text, *args, **kwargs)

                start = time.perf_counter()
                with patch.object(pipeline.extract, "extract_with_usage", tracked_extract), \
                     patch.object(pipeline.tts, "synthesize", budgeted_synthesize):
                    result = pipeline.process_audio(
                        audio_path, founder_id, mode, language=language, channel="synthetic_eval"
                    )
                wall_ms = round((time.perf_counter() - start) * 1000)
                timings = result["timings_ms"]
                row = {
                    "turn": index + 1,
                    "stt_ms": timings.get("stt", 0),
                    "extract_ms": timings.get("extract", 0),
                    "insight_ms": timings.get("insight", 0),
                    "tts_ms": timings.get("tts", 0),
                    "total_ms": timings.get("total", wall_ms),
                    "estimated_cost_inr": float(result.get("estimated_cost_inr", 0.0)),
                    "rule": result["insight"]["rule"],
                }
                estimated_total += row["estimated_cost_inr"]
                if estimated_total > budget_inr:
                    raise RuntimeError("The service-reported estimate exceeded the ₹9.50 guard.")
                rows.append(row)
    return rows


def write_report(rows, *, language, mode, audio_name):
    path = PROJECT / "docs" / "eval" / "latency_baseline.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    stages = ("stt_ms", "extract_ms", "insight_ms", "tts_ms", "total_ms")
    labels = {"stt_ms": "STT", "extract_ms": "Extract", "insight_ms": "Insight",
              "tts_ms": "TTS", "total_ms": "Total"}
    lines = [
        "# End-to-end latency baseline",
        "",
        f"**Clip:** `{audio_name}` (synthetic; not stored in this report)  ",
        f"**Language/mode:** `{language}` / `{mode}`  ",
        f"**Turns:** {len(rows)}  ",
        f"**Total estimated spend:** ₹{sum(row['estimated_cost_inr'] for row in rows):.4f}  ",
        "**Live calls:** yes; synthetic clip only; the report contains no transcript.",
        "",
        "| Stage | Min ms | Median ms | Max ms |",
        "|---|---:|---:|---:|",
    ]
    for stage in stages:
        summary = _summary([row[stage] for row in rows])
        lines.append(f"| {labels[stage]} | {summary['min']:.2f} | {summary['median']:.2f} | {summary['max']:.2f} |")
    lines += ["", "| Turn | Rule | Estimated cost INR |", "|---:|---|---:|"]
    lines += [f"| {row['turn']} | {row['rule']} | {row['estimated_cost_inr']:.4f} |" for row in rows]
    lines += ["", "Costs are estimates from the project configuration, not a provider invoice."]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", required=True, help="Synthetic clip inside samples/synthetic/; 30s max")
    parser.add_argument("--n", type=int, default=5)
    parser.add_argument("--language", default="ta-IN", choices=("ta-IN", "te-IN", "en-IN"))
    parser.add_argument("--mode", default="codemix", choices=("codemix", "transcribe"))
    args = parser.parse_args(argv)
    from app import paid
    paid.require_live_tests()
    rows = run_measurement(args.audio, n=args.n, language=args.language, mode=args.mode)
    print("Per-turn stage timings (ms) and estimated cost:")
    for row in rows:
        print(row)
    print("Summary by stage (min / median / max, ms):")
    for key in ("stt_ms", "extract_ms", "insight_ms", "tts_ms", "total_ms"):
        values = [row[key] for row in rows]
        stats = _summary(values)
        print(f"{key}: {stats['min']} / {stats['median']} / {stats['max']}")
    cost = sum(row["estimated_cost_inr"] for row in rows)
    print(f"Estimated cost per turn: ₹{cost / len(rows):.4f}; total: ₹{cost:.4f} (cap ₹9.50)")
    report_path = write_report(rows, language=args.language, mode=args.mode,
                               audio_name=Path(args.audio).name)
    print(f"Wrote {report_path}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Live measurement stopped safely: {error}", file=sys.stderr)
        raise SystemExit(2)
