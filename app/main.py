"""FastAPI endpoints for one Saakh voice or text turn."""

import asyncio
import json
import logging
import html
import io
import os
import mimetypes
import tempfile
import threading
import time
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import card_routes, card_urls, config, failures, identity, live, mentor, paid, pipeline, store, stt
from app.config import ADVICE_PLANNER_ENABLED, BRAIN, MAX_AUDIO_BYTES, configure_logging
from app.extract import ExtractionError
from app.i18n import UnsupportedLanguage, get_language, get_string

configure_logging()
LOG = logging.getLogger(__name__)


def _needs_phone_pin_login():
    if not config.PHONE_PIN_LOGIN:
        raise StarletteHTTPException(status_code=404)


def _check_pin(founder_id, pin):
    """A PIN is asked for only when PHONE_PIN_LOGIN is on."""
    if config.PHONE_PIN_LOGIN:
        identity.verify_pin(founder_id, pin or "")


def _message(key, language="ta-IN"):
    return {"text": get_string(language, key), "language": language}


def _request_language(request):
    requested = request.headers.get("X-Saakh-Language", "ta-IN")
    try:
        get_language(requested)
        return requested
    except UnsupportedLanguage:
        return "en-IN"


def _error_response(status_code, key, language="ta-IN", *, kind=None):
    """`kind` names the failure class, which the web page turns into a short message."""
    content = {"ok": False, **_message(key, language)}
    if kind:
        content["kind"] = kind
    return JSONResponse(status_code=status_code, content=content)


def _safe_traceback(exc):
    # Error messages can contain request data, so only code locations are logged.
    return " <- ".join(f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
                       for frame in traceback.extract_tb(exc.__traceback__))


def _unsupported_language_response(request):
    return _error_response(400, "unsupported_language", _request_language(request))


@asynccontextmanager
async def lifespan(_app):
    store.init_db()
    if not paid.start_server():
        LOG.warning("Paid services are OFF for this server, so calls will not work.")
    if BRAIN == "agent":
        from app import agent  # Load the system prompt and style examples at startup.
        LOG.info("BRAIN=agent; Gemini conversational agent is active.")
        if not os.environ.get("GEMINI_API_KEY"):
            LOG.warning("GEMINI_API_KEY is missing; agent replies will use a tool summary. Set BRAIN=legacy to roll back.")
    elif ADVICE_PLANNER_ENABLED:
        LOG.info("ADVICE_PLANNER_ENABLED=true; conversational planner is active.")
    else:
        LOG.warning("ADVICE_PLANNER_ENABLED=false; replies use offline conversation templates, not the conversational LLM.")
    card_urls.announce()
    try:
        yield
    finally:
        paid.stop_server()


app = FastAPI(title="Saakh API", version="0.1.0", lifespan=lifespan)
app.include_router(card_routes.router)
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
# Windows can map these to text/plain, which browsers refuse for modules and WebAssembly.
for _type, _suffix in (("text/javascript", ".js"), ("text/javascript", ".mjs"), ("application/wasm", ".wasm")):
    mimetypes.add_type(_type, _suffix)


class WebFiles(StaticFiles):
    """Always revalidated, so the page never mixes scripts from before and after an update."""

    def file_response(self, full_path, *args, **kwargs):
        response = super().file_response(full_path, *args, **kwargs)
        if "vendor" not in Path(full_path).parts:
            response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/web", WebFiles(directory=WEB_DIR), name="web")
app.state.mentor_clients = {"brain": BRAIN, "planner_enabled": ADVICE_PLANNER_ENABLED}


class ConsentRequest(BaseModel):
    channel: Literal["browser", "caller"]
    caller_number: str | None = None
    browser_token: str | None = None
    consent: bool
    language: str | None = None


class IdentityRequest(BaseModel):
    channel: Literal["browser", "caller"] = "browser"
    caller_number: str | None = None
    browser_token: str | None = None
    pin: str = Field(min_length=4, max_length=4, pattern=r"^\d{4}$")
    current_pin: str | None = Field(default=None, min_length=4, max_length=4, pattern=r"^\d{4}$")


class DeleteRequest(BaseModel):
    channel: Literal["browser", "caller"] = "browser"
    caller_number: str | None = None
    browser_token: str | None = None
    pin: str | None = Field(default=None, min_length=4, max_length=4, pattern=r"^\d{4}$")


class CallEndRequest(BaseModel):
    browser_token: str = Field(min_length=24, max_length=200)
    session_id: str = Field(min_length=1, max_length=64)


class UndoRequest(BaseModel):
    browser_token: str = Field(min_length=24, max_length=200)


class CardShareRequest(BaseModel):
    browser_token: str = Field(min_length=24, max_length=200)
    pin: str | None = Field(default=None, min_length=4, max_length=4, pattern=r"^\d{4}$")
    shared: bool


class StreamTurnRequest(BaseModel):
    browser_token: str | None = None
    language: str | None = None
    session_id: str | None = Field(default=None, max_length=64)
    text: str = Field(default="", max_length=5000)
    opening: Literal["silence", "speech"] | None = None
    # Measured by /api/transcribe and passed back for this turn's timing and cost estimate.
    stt_ms: int = Field(default=0, ge=0, le=120_000)
    stt_audio_seconds: float = Field(default=0, ge=0, le=600)


class TextTurnRequest(BaseModel):
    transcript: str = Field(min_length=1, max_length=5000)
    caller_number: str = Field(min_length=10, max_length=32)
    language: str | None = None


@app.exception_handler(identity.ConsentRequired)
async def consent_required_handler(request: Request, _exc: identity.ConsentRequired):
    return _error_response(428, "consent_required", _request_language(request))


@app.exception_handler(identity.PinLocked)
async def pin_locked_handler(request: Request, _exc: identity.PinLocked):
    return _error_response(423, "pin_locked", _request_language(request))


@app.exception_handler(identity.InvalidPin)
async def invalid_pin_handler(request: Request, _exc: identity.InvalidPin):
    return _error_response(403, "invalid_pin", _request_language(request))


@app.exception_handler(identity.PinNotSet)
async def pin_not_set_handler(request: Request, _exc: identity.PinNotSet):
    return _error_response(409, "pin_not_set", _request_language(request))


@app.exception_handler(identity.IdentityError)
async def identity_error_handler(request: Request, _exc: identity.IdentityError):
    return _error_response(400, "identity_error", _request_language(request))


@app.exception_handler(identity.IdentityConfigurationError)
async def identity_configuration_error_handler(
    request: Request, _exc: identity.IdentityConfigurationError
):
    return _error_response(503, "identity_config", _request_language(request))


@app.exception_handler(stt.TranscriptionError)
async def transcription_error_handler(request: Request, exc: stt.TranscriptionError):
    status = exc.status_code if exc.status_code in (400, 402, 403) else 502
    key = {400: "stt_400", 402: "stt_402", 403: "stt_403"}.get(status, "stt_error")
    kind = exc.kind or {402: "credits", 403: "key"}.get(status, "service")
    return _error_response(status, key, _request_language(request), kind=kind)


@app.exception_handler(ExtractionError)
async def extraction_error_handler(request: Request, _exc: ExtractionError):
    return _error_response(502, "extraction_error", _request_language(request))


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, _exc: RequestValidationError):
    return _error_response(422, "validation_error", _request_language(request))


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, _exc: ValueError):
    return _error_response(400, "validation_error", _request_language(request))


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    key = {404: "page_not_found", 413: "audio_too_large"}.get(exc.status_code, "request_error")
    return _error_response(exc.status_code, key, _request_language(request))


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception):
    # Keep error messages and request content out of logs because provider errors
    # can contain request data. The exception class identifies the failure type.
    kind, status, reason = failures.classify(exc)
    LOG.error("Unhandled request failure exception_type=%s kind=%s http=%s reason=%s traceback=%s",
              type(exc).__name__, kind, status, reason, _safe_traceback(exc))
    return _error_response(500, "generic_error", _request_language(request), kind=kind)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/", include_in_schema=False)
def call_page():
    return FileResponse(WEB_DIR / "index.html", media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-cache"})


@app.post("/api/consent")
def consent(request: ConsentRequest, http_request: Request):
    language = request.language
    if language is not None:
        try:
            get_language(language)
        except UnsupportedLanguage:
            return _unsupported_language_response(http_request)
    if request.channel == "caller":
        _needs_phone_pin_login()
    if not request.consent:
        return {"accepted": False, **_message("consent_declined", language or "ta-IN")}
    token = request.browser_token
    if request.channel == "browser" and not token:
        token = identity.new_browser_token()
    founder = identity.identify_or_create(
        request.channel,
        caller_number=request.caller_number,
        browser_token=token,
        consent=True,
        language=language,
    )
    response = {"accepted": True, "slug": founder["slug"], "language": founder["language"],
                "pin_login": config.PHONE_PIN_LOGIN}
    if request.channel == "browser":
        response["browser_token"] = token
    return response


def _existing_founder(channel, *, caller_number=None, browser_token=None):
    return identity.identify_or_create(
        channel,
        caller_number=caller_number,
        browser_token=browser_token,
    )


@app.post("/api/turn", include_in_schema=False)
def turn(
    http_request: Request,
    audio: UploadFile = File(...),
    browser_token: str = Form(...),
    mode: Literal["codemix", "transcribe"] | None = Form(None),
    language: str | None = Form(None),
):
    if language is not None:
        try:
            get_language(language)
        except UnsupportedLanguage:
            return _unsupported_language_response(http_request)
    founder = _existing_founder("browser", browser_token=browser_token)
    language = language or founder.get("language") or "ta-IN"
    if language != founder.get("language"):
        store.set_founder_language(founder["id"], language)
        founder["language"] = language
    mode = mode or get_language(language).default_stt_mode
    suffix = Path(audio.filename or "").suffix.lower()
    if suffix not in (".wav", ".mp3", ".m4a", ".webm"):
        suffix = ".audio"
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix="saakh-turn-", suffix=suffix, delete=False) as temp_file:
            temp_path = Path(temp_file.name)
            total = 0
            while True:
                chunk = audio.file.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_AUDIO_BYTES:
                    raise StarletteHTTPException(status_code=413)
                temp_file.write(chunk)
        if total == 0:
            raise StarletteHTTPException(status_code=400)
        return {"ok": True, **pipeline.process_audio(
            temp_path, founder, mode, language=language, channel="browser"
        )}
    finally:
        audio.file.close()
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


@app.post("/api/turn_text")
def turn_text(request: TextTurnRequest, http_request: Request):
    _needs_phone_pin_login()
    if request.language is not None:
        try:
            get_language(request.language)
        except UnsupportedLanguage:
            return _unsupported_language_response(http_request)
    founder = _existing_founder("caller", caller_number=request.caller_number)
    language = request.language or founder.get("language") or "ta-IN"
    if language != founder.get("language"):
        store.set_founder_language(founder["id"], language)
        founder["language"] = language
    return {"ok": True, **pipeline.process_text(
        request.transcript, founder, language=language, channel="caller"
    )}


@app.post("/api/converse")
async def converse(http_request: Request):
    """Advance a mentor session using JSON text or multipart audio."""
    content_type = http_request.headers.get("content-type", "")
    audio = None
    if "application/json" in content_type:
        try:
            payload = await http_request.json()
        except ValueError:
            return _error_response(400, "validation_error", _request_language(http_request))
        if not isinstance(payload, dict):
            return _error_response(400, "validation_error", _request_language(http_request))
    else:
        try:
            form = await http_request.form()
        except Exception:
            return _error_response(400, "validation_error", _request_language(http_request))
        payload = dict(form)
        audio = form.get("audio")

    requested_language = payload.get("language")
    if requested_language is not None:
        try:
            get_language(requested_language)
        except UnsupportedLanguage:
            return _unsupported_language_response(http_request)
    token = payload.get("browser_token")
    if not token:
        return _error_response(428, "consent_required", requested_language or _request_language(http_request))
    founder = _existing_founder("browser", browser_token=token)
    language = requested_language or founder.get("language") or "ta-IN"
    if language != founder.get("language"):
        store.set_founder_language(founder["id"], language)
        founder["language"] = language

    text = payload.get("text", payload.get("transcript", ""))
    if not isinstance(text, str) or len(text) > 5000:
        return _error_response(422, "validation_error", language)
    mode = payload.get("mode") or get_language(language).default_stt_mode
    if mode not in ("codemix", "transcribe"):
        return _error_response(422, "validation_error", language)
    session_id = payload.get("session_id")
    if session_id is not None and (not isinstance(session_id, str) or len(session_id) > 64):
        return _error_response(422, "validation_error", language)

    temp_path = None
    try:
        if audio is not None:
            if not hasattr(audio, "file"):
                return _error_response(422, "validation_error", language)
            suffix = Path(audio.filename or "").suffix.lower()
            if suffix not in (".wav", ".mp3", ".m4a", ".webm"):
                suffix = ".wav"
            total = 0
            with tempfile.NamedTemporaryFile(prefix="saakh-converse-", suffix=suffix, delete=False) as temp_file:
                temp_path = Path(temp_file.name)
                while True:
                    chunk = audio.file.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_AUDIO_BYTES:
                        raise StarletteHTTPException(status_code=413)
                    temp_file.write(chunk)
            if total == 0:
                raise StarletteHTTPException(status_code=400)
        result = mentor.converse(
            founder, session_id=session_id, language=language, text=text,
            audio_path=temp_path, channel="browser", mode=mode,
            clients=http_request.app.state.mentor_clients,
        )
        return {"ok": True, **result}
    finally:
        if audio is not None and hasattr(audio, "file"):
            audio.file.close()
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


@app.post("/api/transcribe")
def transcribe(
    http_request: Request,
    audio: UploadFile = File(...),
    browser_token: str | None = Form(None),
    language: str | None = Form(None),
):
    """Turn one utterance into text. It changes no session, so the caller may discard it."""
    if not browser_token:
        return _error_response(428, "consent_required", language or _request_language(http_request))
    founder = _existing_founder("browser", browser_token=browser_token)
    language = language or founder.get("language") or "ta-IN"
    try:
        mode = get_language(language).default_stt_mode
    except UnsupportedLanguage:
        return _unsupported_language_response(http_request)
    data = audio.file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise StarletteHTTPException(status_code=413)
    if not data:
        raise StarletteHTTPException(status_code=400)
    started = time.perf_counter()
    with tempfile.NamedTemporaryFile(prefix="saakh-hear-", suffix=".wav", delete=False) as temp_file:
        temp_path = Path(temp_file.name)
        temp_file.write(data)
    try:
        result = stt.transcribe_file(
            temp_path, mode=mode, language_code=language, return_metadata=True,
            client=http_request.app.state.mentor_clients.get("stt"),
        )
    except stt.TranscriptionError as exc:
        if exc.kind or exc.status_code is not None:
            raise
        result = {"transcript": "", "audio_seconds": stt.audio_duration_seconds(temp_path)}
    finally:
        temp_path.unlink(missing_ok=True)
    return {"ok": True, "transcript": result["transcript"].strip(),
            "audio_seconds": result["audio_seconds"] or 0,
            "stt_ms": round((time.perf_counter() - started) * 1000)}


@app.post("/api/converse/stream")
async def converse_stream(request: StreamTurnRequest, http_request: Request):
    """Stream one turn as JSON lines: session, reply, audio (per sentence), then done."""
    if request.language is not None:
        try:
            get_language(request.language)
        except UnsupportedLanguage:
            return _unsupported_language_response(http_request)
    if not request.browser_token:
        return _error_response(428, "consent_required", request.language or _request_language(http_request))
    founder = _existing_founder("browser", browser_token=request.browser_token)
    language = request.language or founder.get("language") or "ta-IN"
    if language != founder.get("language"):
        store.set_founder_language(founder["id"], language)
        founder["language"] = language

    loop = asyncio.get_running_loop()
    events = asyncio.Queue()
    turn = live.Turn(lambda event: loop.call_soon_threadsafe(events.put_nowait, event))
    clients = {**http_request.app.state.mentor_clients, "turn": turn}

    def work():
        try:
            with live.finishing(turn):
                result = mentor.converse(
                    founder, session_id=request.session_id, language=language, text=request.text,
                    channel="browser", clients=clients, opening=request.opening,
                    stt_meta={"stt_ms": request.stt_ms, "audio_seconds": request.stt_audio_seconds}
                    if request.stt_audio_seconds else None,
                )
            result.pop("audio_b64", None)
            result.pop("audio_chunks_b64", None)
            turn.send({"type": "done", "ok": True, **result})
        except live.TurnCancelled:
            LOG.info("Streamed turn cancelled by the caller.")
        except Exception as exc:
            kind, status, reason = failures.classify(exc)
            LOG.error("Streamed turn failed exception_type=%s kind=%s http=%s reason=%s traceback=%s",
                      type(exc).__name__, kind, status, reason, _safe_traceback(exc))
            turn.send({"type": "error", "ok": False, "kind": kind, **_message("generic_error", language)})

    async def lines():
        threading.Thread(target=work, daemon=True).start()
        try:
            while True:
                try:
                    event = await asyncio.wait_for(events.get(), 0.1)
                except asyncio.TimeoutError:
                    # While the agent thinks nothing is sent, so a hang-up must be polled.
                    if await http_request.is_disconnected():
                        return
                    continue
                yield json.dumps(event, ensure_ascii=False) + "\n"
                if event["type"] in ("done", "error"):
                    return
        finally:
            turn.cancel.set()

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.post("/api/call/end")
def call_end(request: CallEndRequest, http_request: Request):
    """The caller has hung up: write the notes of the call in the background."""
    founder = _existing_founder("browser", browser_token=request.browser_token)
    clients = http_request.app.state.mentor_clients
    if clients.get("brain") == "agent" and store.get_conversation_session(request.session_id, founder["id"]):
        from app import call_notes
        call_notes.after_call(founder["id"], request.session_id, clients)
    return {"ok": True}


def _identity_for_request(channel, caller_number, browser_token):
    return _existing_founder(
        channel, caller_number=caller_number, browser_token=browser_token
    )


@app.post("/api/pin")
def pin(request: IdentityRequest, http_request: Request):
    _needs_phone_pin_login()
    founder = _identity_for_request(request.channel, request.caller_number, request.browser_token)
    identity.set_pin(founder["id"], request.pin, current_pin=request.current_pin)
    return {"ok": True, **_message("pin_saved", _request_language(http_request))}


@app.post("/api/delete-my-data")
def delete_my_data(request: DeleteRequest, http_request: Request):
    """Wipe this persona and start an empty one for the same browser."""
    if request.channel == "caller":
        _needs_phone_pin_login()
    founder = _identity_for_request(request.channel, request.caller_number, request.browser_token)
    _check_pin(founder["id"], request.pin)
    fresh = store.start_fresh(founder["id"])
    if fresh is None:
        raise StarletteHTTPException(status_code=404)
    return {"ok": True, "slug": fresh["slug"], **_message("data_deleted", _request_language(http_request))}


@app.post("/api/undo")
def undo_last_turn(request: UndoRequest, http_request: Request):
    founder = _existing_founder("browser", browser_token=request.browser_token)
    result = store.undo_last_confirmed_turn(founder["id"])
    if result is None:
        return JSONResponse(status_code=409, content={"ok": False, **_message("undo_nothing", founder["language"])})
    return {"ok": True, **result, **_message("undo_done", founder["language"])}


@app.post("/api/card/share")
def set_card_share(request: CardShareRequest):
    founder = _existing_founder("browser", browser_token=request.browser_token)
    _check_pin(founder["id"], request.pin)
    if not store.set_card_sharing(founder["id"], request.shared):
        raise StarletteHTTPException(status_code=404)
    key = "card_shared" if request.shared else "card_unshared"
    return {"ok": True, "shared": request.shared, **_message(key, founder["language"])}


@app.get("/api/founders/{slug}/summary")
def founder_summary(slug: str):
    summary = store.public_summary(slug)
    if summary is None:
        raise StarletteHTTPException(status_code=404)
    return summary


@app.get("/api/card/{slug}")
def card_json(slug: str, http_request: Request):
    result = store.public_card(slug)
    if result is None:
        raise StarletteHTTPException(status_code=404)
    if result["shared"]:
        result.update(_card_links(slug, http_request))
    return result


def _card_links(slug, request):
    base, local_only = card_urls.address(card_urls.listening_port(request))
    encoded = quote(slug, safe="")
    return {"card_url": f"{base}/card/{encoded}", "qr_url": f"{base}/api/card/{encoded}/qr", "local_only": local_only}


def _money_for_card(value):
    if value is None:
        return "Not available"
    number = float(value)
    return f"₹{number:,.2f}" if not number.is_integer() else f"₹{int(number):,}"


@app.get("/card/{slug}", response_class=HTMLResponse, name="founder_card")
def founder_card(slug: str, http_request: Request):
    result = store.public_card(slug)
    if result is None:
        raise StarletteHTTPException(status_code=404)
    if not result["shared"]:
        content = "<h1>Saakh Card</h1><p>Saakh is an AI assistant.</p><p>This card is not shared.</p>"
    else:
        date_range = result["date_range"]
        dates = "Not available" if not date_range else f"{date_range['from']} to {date_range['to']}"
        sales = result["sales_range"]
        sales_range = "Not available" if not sales else (
            f"{_money_for_card(sales['min'])} to {_money_for_card(sales['max'])}"
        )
        grades = result["grade_mix"]
        badge = f'<p class="badge">{html.escape(result["demo_badge"])}</p>' if result["is_demo"] else ""
        links = _card_links(slug, http_request)
        qr_path = html.escape(links["qr_url"], quote=True)
        card_address = html.escape(links["card_url"], quote=True)
        if links["local_only"]:
            badge += '<p class="badge">A phone cannot open this link or QR now. Saakh is accepting only this computer.</p>'
        content = (
            '<h1>Saakh Card</h1><p>Saakh is an AI assistant.</p>' + badge +
            f'<dl><dt>Date range</dt><dd>{html.escape(dates)}</dd>'
            f'<dt>Business days recorded</dt><dd>{result["business_days_recorded"]}</dd>'
            f'<dt>Daily sales range</dt><dd>{html.escape(sales_range)}</dd>'
            f'<dt>Grade mix (A / B / C)</dt><dd>{grades["A"]} / {grades["B"]} / {grades["C"]}</dd>'
            f'<dt>Hash-chain status</dt><dd>{html.escape(result["hash_chain_status"])}</dd></dl>'
            '<p>Private names and household details are hidden.</p>'
            f'<p><img src="{qr_path}" width="180" height="180" alt="QR code for this Saakh Card"><br>'
            f'<small>QR address: <a href="{card_address}">{card_address}</a></small></p>'
        )
    return HTMLResponse(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Saakh Card</title><style>body{font:18px system-ui;max-width:42rem;margin:2rem auto;padding:1rem;color:#143b39}'
        'dl{display:grid;grid-template-columns:1fr 1fr;gap:.8rem;border:1px solid #9bbab5;padding:1.2rem;border-radius:1rem}'
        'dt{font-weight:600}small{overflow-wrap:anywhere}.badge{display:inline-block;background:#fff2c2;padding:.5rem;border-radius:.5rem}'
        '@media print{body{margin:0}}</style><body>' + content + '</body></html>'
    )


@app.get("/api/card/{slug}/qr")
def card_qr(slug: str, http_request: Request):
    result = store.public_card(slug)
    if result is None or not result["shared"]:
        raise StarletteHTTPException(status_code=404)
    import qrcode
    from qrcode.image.svg import SvgPathImage

    target = _card_links(slug, http_request)["card_url"]
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=4)
    qr.add_data(target)
    qr.make(fit=True)
    image = qr.make_image(image_factory=SvgPathImage)
    output = io.BytesIO()
    image.save(output)
    return Response(content=output.getvalue(), media_type="image/svg+xml",
                    headers={"Cache-Control": "private, no-store"})
