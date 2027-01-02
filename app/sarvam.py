"""One shared Sarvam client, so that each request does not open a new secure connection."""

from functools import lru_cache
import os

from app import paid


@lru_cache(maxsize=1)
def _client(key):
    import httpx
    from sarvamai import SarvamAI

    class GuardedClient(httpx.Client):
        """Every request of the Sarvam library passes here, so none can slip past the gate."""

        def send(self, request, **options):
            paid.check("sarvam")
            return super().send(request, **options)

    # Callers pause between turns, so connections are kept for a minute instead of 5 seconds.
    return SarvamAI(api_subscription_key=key, httpx_client=GuardedClient(
        timeout=60, follow_redirects=True, limits=httpx.Limits(keepalive_expiry=60)))


def client():
    return _client(os.environ["SARVAM_API_KEY"])
