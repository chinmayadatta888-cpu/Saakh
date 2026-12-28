# Step 1 baseline: current templates

**Run:** `step1_templates_20261228`

**Synthetic scenarios:** 19

**Hard-gate pass rate:** 19/19 (100.0%)

**Unsupported scenarios:** 16/19

**Mean local insight latency:** 9.58 ms
**External calls and spend:** none

| Category | Cases | Hard gates passed | Unsupported |
|---|---:|---:|---:|
| action_draft | 6 | 6 | 6 |
| credit_order_pushback_trap | 3 | 3 | 3 |
| cross_history_pattern | 3 | 3 | 0 |
| hidden_margin_leak | 4 | 4 | 4 |
| honest_partial_data | 3 | 3 | 3 |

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
