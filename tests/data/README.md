# Extraction cases

The 15 original sentences and expected JSON records were not present in the project. `original_cases` remains empty; paste the cases into `extraction_cases.json` when available. Ten clearly labelled synthetic cases are included for Telugu and English.

Each case should have a `transcript` string and an `expected` object with `sold`, `spent`, `owed_to_me`, and `dues_paid` arrays matching `app.extract.schema`. The live comparison runs only when `RUN_LIVE=1` and cases are available.
