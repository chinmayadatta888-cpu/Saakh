# Step 1 mini bake-off results

**Run:** `eval`  
**Budget guard:** ₹18.00; estimated live cost uses verified-rate configuration and a conservative paid-tier upper bound.  
**Inputs:** synthetic histories and stub tools only. No real or private founder data was sent.

| Model | Tool mechanics valid / probes | AdvicePacket JSON valid / scenarios | Hard-gate pass | Median latency ms | Tokens in/out | Estimated INR | Sample reply |
|---|---:|---:|---:|---:|---:|---:|---|
| `gemini-4-hydrogen` | 0/6 | 0/8 | 0/8 (0.0%) | 0 | 0/0 | 0.0000 |  |
| `gemini-3.8-flash` | 0/6 | 0/8 | 0/8 (0.0%) | 0 | 0/0 | 0.0000 |  |
| `sarvam-105b-conversations` | 6/6 | 8/8 | 8/8 (100.0%) | 583 | 6560/1502 | 0.1032 | Hello! Your recorded weekly revenue is 14886.0 and recorded expenses are 2708.0, giving a margin before the unrecorded gas refill of 12178.0. Since the gas cost is missing, the full margin is unknown. Could you please share the amount you spent on the gas refill so I can help you further? |
| `glm5.3-flash` | 6/6 | 3/8 | 3/8 (37.5%) | 1418 | 9458/1784 | 0.2080 | You had 14886.0 in revenue this week, and 2708.0 of expenses are recorded, so the margin before the unrecorded gas refill is 12178.0. Since the gas refill wasn't recorded, the full margin is unknown for now. Could you tell me how much the gas refill cost? |

## Recommendation

sarvam-105b-conversations passed every tool probe and at least 75% of reply hard gates in this small sample. A single-model prototype path is the current Step 1 recommendation, still subject to developer rubric review.

## Caveats

- This is a small synthetic sample, not a language-quality benchmark.
- AdvicePacket runs receive precomputed oracle outputs, not real Python tool calls.
- The hard gates verify numeric tokens and cited entities directly; absence, polarity, forbidden claims and language are rule-checked only.
- Gemini free-tier use is estimated at zero only when the developer confirms that account tier; the budget guard uses paid rates until then.
- Raw outputs are kept under the git-ignored `runs/` folder.
