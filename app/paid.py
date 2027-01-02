"""The one gate in front of every outside service that costs money or quota.

Nothing may call Sarvam, Gemini, Tavily or data.gov.in unless one of these is true:
- the web server itself is running, or
- ALLOW_LIVE_TESTS=1 is set in the shell (never in .env), for a deliberate live script or test.
ALLOW_LIVE_TESTS=0 turns the services off for the server as well, for example for a browser test.

Once the day's estimated spend reaches DAILY_BUDGET_INR, every paid call is refused until midnight, India time.
"""

from contextlib import contextmanager
from contextvars import ContextVar
import logging
import math
import os
import sys

from app import ledger

LOG = logging.getLogger(__name__)
DEFAULT_DAILY_BUDGET_INR = 100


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


def daily_budget():
    """DAILY_BUDGET_INR, or the default when it is missing or not a sensible number."""
    text = os.environ.get("DAILY_BUDGET_INR", "").strip()
    try:
        value = float(text or DEFAULT_DAILY_BUDGET_INR)
    except ValueError:
        value = -1
    if value >= 0 and math.isfinite(value):
        return value
    LOG.warning("Ignoring invalid DAILY_BUDGET_INR; using %s.", DEFAULT_DAILY_BUDGET_INR)
    return DEFAULT_DAILY_BUDGET_INR


def _source():
    return "server" if _server else "live_test"


def begin(provider, measure):
    """Call this right before every request: it may raise, and otherwise counts one call."""
    if not (_server or live_tests_allowed()):
        raise PaidCallError("blocked", f"live {provider} calls are off; set ALLOW_LIVE_TESTS=1 to allow them")


    try:
        # Services without a rate are free, so they go on working after the budget is used up.
        over = bool(ledger.RATES["rates"][provider]) and ledger.spent() >= daily_budget()
        if not over:
            ledger.add(provider, _source(), **{measure: 1})
    except Exception as exc:
        # Spending that cannot be counted cannot be limited either, so nothing is sent.
        LOG.error("The usage ledger cannot be written, so paid calls are stopped. error=%s", type(exc).__name__)
        raise PaidCallError("blocked", "the usage ledger cannot be written") from None
    if over:
        LOG.error("Daily budget of Rs %g reached, so the %s call was not made.", daily_budget(), provider)
        raise PaidCallError("budget", "the daily budget is used up")


def record(provider, **counts):
    """Add what a request used. The request is over, so a problem here must not lose its answer."""
    try:
        ledger.add(provider, _source(), **counts)
    except Exception as exc:
        LOG.error("Usage of %s was not counted. error=%s", provider, type(exc).__name__)


def _count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def record_tokens(provider, usage, *, request_size, reply_tokens=0):
    """Token counts from the provider, or a guess from the request's size when it sent none."""
    usage = usage if isinstance(usage, dict) else {}

    def first(*names):
        return next((_count(usage[name]) for name in names if _count(usage.get(name)) is not None), None)
    sent = first("prompt_tokens", "total_input_tokens", "input_tokens")
    answered = first("completion_tokens", "total_output_tokens", "output_tokens")
    if sent is None or answered is None:
        record(provider, input_tokens=request_size // 3, output_tokens=reply_tokens, estimated_token_calls=1)
        return
    details = usage.get("prompt_tokens_details")
    cached = _count(details.get("cached_tokens")) if isinstance(details, dict) else 0
    record(provider, input_tokens=sent, cached_input_tokens=min(sent, cached or 0),
           output_tokens=answered + (first("total_thought_tokens") or 0))


_audio_seconds = ContextVar("audio_seconds", default=None)


@contextmanager
def audio_length(seconds):
    """Tells the speech client how long the recording is, which the request itself does not say."""
    token = _audio_seconds.set(seconds)
    try:
        yield
    finally:
        _audio_seconds.reset(token)


def audio_seconds(size):
    """Seconds of the recording being sent, billed as whole seconds. Unknown length: a high guess from its size."""
    return math.ceil(_audio_seconds.get() or size / 4000)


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
