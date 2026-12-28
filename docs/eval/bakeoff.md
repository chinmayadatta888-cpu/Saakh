# Step 1 mini bake-off

**Status: live bake-off pending.** No external model calls were made while
building this evaluation. The results table is intentionally blank until the
developer runs the capped command with synthetic prompts and keys supplied in
the PowerShell process environment.

The configured candidates are Gemini 4 Hydrogen, Gemini 3.8 Flash, Sarvam 105B
Conversations, and GLM 5.3 Flash through Sarvam Token Factory. The last
candidate uses Sarvam's V2 chat-completions endpoint. If the Token Factory
candidate rejects the function-call request, the script records it as skipped
and continues with the remaining candidates.

## Results

| Model | Tool mechanics valid / probes | AdvicePacket JSON valid / scenarios | Hard-gate pass | Median latency ms | Tokens in/out | Estimated INR | Sample reply |
|---|---:|---:|---:|---:|---:|---:|---|
| `gemini-4-hydrogen` | pending | pending | pending | pending | pending | pending | pending |
| `gemini-3.8-flash` | pending | pending | pending | pending | pending | pending | pending |
| `sarvam-105b-conversations` | pending | pending | pending | pending | pending | pending | pending |
| `glm5.3-flash` | pending | pending | pending | pending | pending | pending | pending |

## Recommendation rule

No winner can be recommended before the live results exist. If either Sarvam
model passes the tool-call checks and the reply hard gates, prefer a single
model for this prototype. Otherwise keep Python as the planner and evaluate a
split path: an English planner followed by a constrained native-language
rewrite. The rewrite must still pass the verifier before any reply is spoken.

## Caveats

- This is a small synthetic sample, not a language-quality benchmark.
- The AdvicePacket prompts contain oracle-computed tool outputs, not real tools
  and not a production database.
- Verifier checks cover numeric tokens, cited entities, selected false-absence
  phrases, polarity, citations and forbidden phrases. Other claims are only
  rule-checked, not proven true.
- Rate fields in `scripts/bakeoff_config.json` are marked `verify`; the script
  requires `--rates-verified` and applies a conservative paid-rate budget guard
  even when a Gemini free tier is expected.
- Every live input is synthetic. No real or private founder data is allowed.
- Token usage comes from provider responses where available; otherwise the report uses conservative prompt-byte and output-cap estimates.
