"""Keep the test suite offline even when the developer enables the live planner locally."""

import os

os.environ["ADVICE_PLANNER_ENABLED"] = "false"
os.environ["BRAIN"] = "legacy"

from app import prices  # noqa: E402  Loads .env, so the search keys can be removed after it.

for _name in ("TAVILY_API_KEY", "DATA_GOV_IN_API_KEY"):
    os.environ.pop(_name, None)
prices.default_prefetcher = lambda: None  # Tests that want one pass their own.
