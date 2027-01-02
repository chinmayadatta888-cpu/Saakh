"""The one gate in front of every outside service that costs money or quota.

Nothing may call Sarvam, Gemini, Tavily or data.gov.in unless one of these is true:
- the web server itself is running, or
- ALLOW_LIVE_TESTS=1 is set in the shell (never in .env), for a deliberate live script or test.
ALLOW_LIVE_TESTS=0 turns the services off for the server as well, for example for a browser test.
"""

import os
import sys


class PaidCallError(RuntimeError):
    """A paid call was stopped before it left this computer. `kind` is read by app.failures."""

    def __init__(self, kind, reason):
        super().__init__(reason)
        self.kind, self.reason = kind, reason


_server = False


def _switch():
    return os.environ.get("ALLOW_LIVE_TESTS", "").strip()


def live_tests_allowed():
    return _switch() == "1"


def start_server():
    """Called when the web server starts. A test run never counts as the server."""
    global _server
    _server = "pytest" not in sys.modules and _switch() != "0"
    return _server


def stop_server():
    global _server
    _server = False


def check(provider):
    """Raise unless a call to this provider may be made now."""
    if not (_server or live_tests_allowed()):
        raise PaidCallError("blocked", f"live {provider} calls are off; set ALLOW_LIVE_TESTS=1 to allow them")


def require_live_tests():
    """Stop a live script before it does any work, unless live calls were allowed on purpose."""
    if not live_tests_allowed():
        raise SystemExit("Stopped: this script calls paid services. No call was made.\n"
                         "To allow it in this window only, run:  $env:ALLOW_LIVE_TESTS = '1'")


def warn():
    if live_tests_allowed():
        line = "!" * 78
        print(f"{line}\n!!  WARNING: ALLOW_LIVE_TESTS=1. Tests and scripts can now make REAL, PAID calls\n"
              f"!!  to Sarvam, Gemini and Tavily. Turn it off:  Remove-Item Env:ALLOW_LIVE_TESTS\n{line}",
              file=sys.stderr, flush=True)
