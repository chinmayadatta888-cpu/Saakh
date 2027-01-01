"""One shared Sarvam client, so that each request does not open a new secure connection."""

from functools import lru_cache
import os


@lru_cache(maxsize=1)
def _client(key):
    import httpx
    from sarvamai import SarvamAI
    # Callers pause between turns, so connections are kept for a minute instead of 5 seconds.
    return SarvamAI(api_subscription_key=key, httpx_client=httpx.Client(
        timeout=60, follow_redirects=True, limits=httpx.Limits(keepalive_expiry=60)))


def client():
    return _client(os.environ["SARVAM_API_KEY"])
