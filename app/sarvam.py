"""One shared Sarvam client, so that each request does not open a new secure connection."""

from functools import lru_cache
import json
import os

import httpx

from app import paid


def _usage_of(body):
    """The usage block of a JSON or streamed reply, and how many pieces a stream had (about one token each)."""
    text = body.decode("utf-8", "replace").strip()
    pieces = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
    for piece in reversed(pieces or [text]):
        try:
            usage = json.loads(piece).get("usage")
        except (ValueError, AttributeError):
            continue
        if usage:
            return usage, len(pieces)
    return None, len(pieces)


class MeteredClient(httpx.Client):
    """Every request of the Sarvam library passes here, so none can slip past the gate or the ledger."""

    def send(self, request, **options):
        path = request.url.path
        service = "tts" if "text-to-speech" in path else "stt" if "speech-to-text" in path else "llm"
        body = request.read()
        paid.begin("sarvam", f"{service}_calls")
        if service == "tts":
            used = {"tts_characters": len(json.loads(body).get("text") or "")}
        else:
            used = {"stt_seconds": paid.audio_seconds(len(body))} if service == "stt" else {}
        try:
            response = super().send(request, **options)
        except Exception:
            # It may have been done, and billed, without us hearing the answer.
            paid.record("sarvam", failed_calls=1, **used)
            if service == "llm":
                paid.record_tokens("sarvam", None, request_size=len(body))
            raise
        if response.status_code >= 400:
            paid.record("sarvam", failed_calls=1)
        elif service == "llm":
            self._count_tokens(response, len(body))
        else:
            paid.record("sarvam", **used)
        return response

    @staticmethod
    def _count_tokens(response, request_size):
        """Read the token counts when the reply ends, also when the caller stops listening halfway."""
        if response.is_stream_consumed:
            usage, _pieces = _usage_of(response.content)
            paid.record_tokens("sarvam", usage, request_size=request_size)
            return
        read = response.iter_bytes

        def counted(chunk_size=None):
            heard = bytearray()
            try:
                for chunk in read(chunk_size):
                    heard += chunk
                    yield chunk
            finally:
                usage, pieces = _usage_of(bytes(heard))
                paid.record_tokens("sarvam", usage, request_size=request_size, reply_tokens=pieces)
        response.iter_bytes = counted


@lru_cache(maxsize=1)
def _client(key):
    from sarvamai import SarvamAI
    # Callers pause between turns, so connections are kept for a minute instead of 5 seconds.
    return SarvamAI(api_subscription_key=key, httpx_client=MeteredClient(
        timeout=60, follow_redirects=True, limits=httpx.Limits(keepalive_expiry=60)))


def client():
    return _client(os.environ["SARVAM_API_KEY"])
