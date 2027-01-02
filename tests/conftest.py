"""Keep the test suite offline even when the developer enables the live planner locally."""

import os
import socket
import tempfile

os.environ["ADVICE_PLANNER_ENABLED"] = "false"
os.environ["BRAIN"] = "legacy"

# Tests never touch the real usage counts, unless they really spend something.
if os.environ.get("ALLOW_LIVE_TESTS", "").strip() != "1":
    _ledger_folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["USAGE_LEDGER_PATH"] = os.path.join(_ledger_folder.name, "usage.db")

from app import paid, prices  # noqa: E402  Loads .env, so the search keys can be removed after it.

for _name in ("TAVILY_API_KEY", "DATA_GOV_IN_API_KEY"):
    os.environ.pop(_name, None)

# Second lock: even code that forgets the gate in app/paid.py cannot leave this computer during a test.
_connect = socket.socket.connect


def _local_only(self, address):
    if self.type == socket.SOCK_DGRAM:  # "Connecting" a UDP socket sends nothing. app/card_urls.py does it.
        return _connect(self, address)
    host = str(address[0]) if isinstance(address, tuple) else "local"
    if host not in {"127.0.0.1", "::1", "localhost", "local"}:
        raise AssertionError("A test tried to reach the internet. Use a fake, or set ALLOW_LIVE_TESTS=1 on purpose.")
    return _connect(self, address)


if not paid.live_tests_allowed():
    socket.socket.connect = _local_only
prices.default_prefetcher = lambda: None  # Tests that want one pass their own.
