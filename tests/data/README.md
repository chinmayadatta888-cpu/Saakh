# Extraction cases

The 15 original sentences and expected JSON records were not present in the project. Paste them into `extraction_cases.json` when available.

Each case should have a `transcript` string and an `expected` object with `sold`, `spent`, and `owed_to_me` arrays matching `app.extract.schema`. The file is currently an empty list. The live comparison runs only when `RUN_LIVE=1` and cases are available.
