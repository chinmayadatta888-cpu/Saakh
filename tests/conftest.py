"""Keep the test suite offline even when the developer enables the live planner locally."""

import os

os.environ["ADVICE_PLANNER_ENABLED"] = "false"
os.environ["BRAIN"] = "legacy"
