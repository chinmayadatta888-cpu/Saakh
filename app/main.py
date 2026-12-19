"""FastAPI endpoints for one Saakh voice or text turn."""

import logging
import tempfile
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import identity, pipeline, store, stt
from app.config import MAX_AUDIO_BYTES, configure_logging
from app.extract import ExtractionError

configure_logging()
LOG = logging.getLogger(__name__)


def _message(text_en, text_ta):
    return {"text_en": text_en, "text_ta": text_ta}


def _error_response(status_code, text_en, text_ta):
    return JSONResponse(status_code=status_code, content={"ok": False, **_message(text_en, text_ta)})


@asynccontextmanager
async def lifespan(_app):
    store.init_db()
    yield


app = FastAPI(title="Saakh API", version="0.1.0", lifespan=lifespan)
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
app.mount("/web", StaticFiles(directory=WEB_DIR), name="web")


class ConsentRequest(BaseModel):
    channel: Literal["browser", "caller"]
    caller_number: str | None = None
    browser_token: str | None = None
    consent: bool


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
    pin: str = Field(min_length=4, max_length=4, pattern=r"^\d{4}$")


class TextTurnRequest(BaseModel):
    transcript: str = Field(min_length=1, max_length=5000)
    caller_number: str = Field(min_length=10, max_length=32)


@app.exception_handler(identity.ConsentRequired)
async def consent_required_handler(_request: Request, _exc: identity.ConsentRequired):
    return _error_response(428, "Please accept the consent notice before starting.",
                           "தொடங்குவதற்கு முன் ஒப்புதல் அளிக்கவும்.")


@app.exception_handler(identity.PinLocked)
async def pin_locked_handler(_request: Request, _exc: identity.PinLocked):
    return _error_response(423, "PIN checks are locked for 15 minutes. Try again later.",
                           "ஐந்து தவறான முயற்சிகளுக்குப் பிறகு PIN 15 நிமிடங்கள் பூட்டப்படும்.")


@app.exception_handler(identity.InvalidPin)
async def invalid_pin_handler(_request: Request, _exc: identity.InvalidPin):
    return _error_response(403, "PIN is incorrect.", "PIN தவறாக உள்ளது.")


@app.exception_handler(identity.PinNotSet)
async def pin_not_set_handler(_request: Request, _exc: identity.PinNotSet):
    return _error_response(409, "Set a PIN before using this action.",
                           "இந்தச் செயலைப் பயன்படுத்துவதற்கு முன் PIN அமைக்கவும்.")


@app.exception_handler(identity.IdentityError)
async def identity_error_handler(_request: Request, _exc: identity.IdentityError):
    return _error_response(400, "We could not use this profile request. Check the details and try again.",
                           "சுயவிவரக் கோரிக்கையைப் பயன்படுத்த முடியவில்லை. விவரங்களைச் சரிபார்த்து மீண்டும் முயற்சிக்கவும்.")


@app.exception_handler(identity.IdentityConfigurationError)
async def identity_configuration_error_handler(
    _request: Request, _exc: identity.IdentityConfigurationError
):
    return _error_response(
        503,
        "The profile security key is missing or too short. Check PHONE_HASH_KEY in the local settings; it must be at least 32 characters, then restart the server.",
        "சுயவிவரப் பாதுகாப்பு அமைப்பு இல்லை அல்லது போதுமான நீளமில்லை. உள்ளூர் அமைப்பில் PHONE_HASH_KEY குறைந்தது 32 எழுத்துகள் உள்ளதா எனச் சரிபார்த்து சேவையகத்தை மீண்டும் தொடங்கவும்.",
    )


@app.exception_handler(stt.TranscriptionError)
async def transcription_error_handler(_request: Request, exc: stt.TranscriptionError):
    status = exc.status_code if exc.status_code in (400, 402, 403) else 502
    messages = {
        400: ("The audio could not be read. Check its format and try again.",
              "ஒலிப்பதிவைப் படிக்க முடியவில்லை. அதன் வடிவத்தைச் சரிபார்த்து மீண்டும் முயற்சிக்கவும்."),
        402: ("Speech service credits are unavailable. Check the service balance.",
              "பேச்சுச் சேவைக்கான கிரெடிட் இல்லை. சேவை இருப்பைச் சரிபார்க்கவும்."),
        403: ("Speech service access was refused. Check that the service is enabled.",
              "பேச்சுச் சேவைக்கான அணுகல் மறுக்கப்பட்டது. சேவை அனுமதியைச் சரிபார்க்கவும்."),
        502: ("We could not transcribe that audio. Please try again.",
              "ஒலிப்பதிவை எழுத்தாக்க முடியவில்லை. மீண்டும் முயற்சிக்கவும்."),
    }
    return _error_response(status, *messages[status])


@app.exception_handler(ExtractionError)
async def extraction_error_handler(_request: Request, _exc: ExtractionError):
    return _error_response(502, "We could not read the business details. Please try again.",
                           "வணிக விவரங்களைப் புரிந்துகொள்ள முடியவில்லை. மீண்டும் முயற்சிக்கவும்.")


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, _exc: RequestValidationError):
    return _error_response(422, "Some details are missing or invalid. Check them and try again.",
                           "சில விவரங்கள் விடுபட்டுள்ளன அல்லது தவறாக உள்ளன. சரிபார்த்து மீண்டும் முயற்சிக்கவும்.")


@app.exception_handler(ValueError)
async def value_error_handler(_request: Request, _exc: ValueError):
    return _error_response(400, "We could not use those details. Check them and try again.",
                           "அந்த விவரங்களைப் பயன்படுத்த முடியவில்லை. சரிபார்த்து மீண்டும் முயற்சிக்கவும்.")


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(_request: Request, exc: StarletteHTTPException):
    messages = {
        404: ("This page or record was not found.", "இந்தப் பக்கம் அல்லது பதிவு கிடைக்கவில்லை."),
        413: ("The audio file is too large. Please choose a smaller file.",
              "ஒலிக்கோப்பு மிகப் பெரியது. சிறிய கோப்பைத் தேர்ந்தெடுக்கவும்."),
    }
    return _error_response(exc.status_code, *messages.get(
        exc.status_code,
        ("The request could not be completed.", "கோரிக்கையை நிறைவேற்ற முடியவில்லை."),
    ))


@app.exception_handler(Exception)
async def unexpected_error_handler(_request: Request, exc: Exception):
    # Keep error messages and request content out of logs because provider errors
    # can contain request data. The exception class identifies the failure type.
    safe_traceback = " <- ".join(
        f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
        for frame in traceback.extract_tb(exc.__traceback__)
    )
    LOG.error("Unhandled request failure exception_type=%s traceback=%s",
              type(exc).__name__, safe_traceback)
    return _error_response(500, "Something went wrong. Please try again.",
                           "ஏதோ தவறு ஏற்பட்டது. மீண்டும் முயற்சிக்கவும்.")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/", include_in_schema=False)
def call_page():
    return FileResponse(WEB_DIR / "index.html", media_type="text/html; charset=utf-8")


@app.post("/api/consent")
def consent(request: ConsentRequest):
    if not request.consent:
        return {"accepted": False, **_message(
            "No profile was created. Accept consent before Saakh saves records.",
            "சுயவிவரம் உருவாக்கப்படவில்லை. பதிவுகளைச் சேமிக்க ஒப்புதல் அளிக்கவும்.",
        )}
    token = request.browser_token
    if request.channel == "browser" and not token:
        token = identity.new_browser_token()
    founder = identity.identify_or_create(
        request.channel,
        caller_number=request.caller_number,
        browser_token=token,
        consent=True,
    )
    response = {"accepted": True, "slug": founder["slug"]}
    if request.channel == "browser":
        response["browser_token"] = token
    return response


def _existing_founder(channel, *, caller_number=None, browser_token=None):
    return identity.identify_or_create(
        channel,
        caller_number=caller_number,
        browser_token=browser_token,
    )


@app.post("/api/turn")
def turn(
    audio: UploadFile = File(...),
    browser_token: str = Form(...),
    mode: Literal["codemix", "transcribe"] = Form("codemix"),
):
    founder = _existing_founder("browser", browser_token=browser_token)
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
        return {"ok": True, **pipeline.process_audio(temp_path, founder, mode, channel="browser")}
    finally:
        audio.file.close()
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


@app.post("/api/turn_text")
def turn_text(request: TextTurnRequest):
    founder = _existing_founder("caller", caller_number=request.caller_number)
    return {"ok": True, **pipeline.process_text(
        request.transcript, founder, channel="caller"
    )}


def _identity_for_request(channel, caller_number, browser_token):
    return _existing_founder(
        channel, caller_number=caller_number, browser_token=browser_token
    )


@app.post("/api/pin")
def pin(request: IdentityRequest):
    founder = _identity_for_request(request.channel, request.caller_number, request.browser_token)
    identity.set_pin(founder["id"], request.pin, current_pin=request.current_pin)
    return {"ok": True, **_message("PIN saved.", "PIN சேமிக்கப்பட்டது.")}


@app.post("/api/delete-my-data")
def delete_my_data(request: DeleteRequest):
    founder = _identity_for_request(request.channel, request.caller_number, request.browser_token)
    identity.delete_founder(founder["id"], request.pin)
    return {"ok": True, **_message("Your saved profile and records were deleted.",
                                   "உங்கள் சுயவிவரமும் பதிவுகளும் நீக்கப்பட்டன.")}


@app.get("/api/founders/{slug}/summary")
def founder_summary(slug: str):
    summary = store.public_summary(slug)
    if summary is None:
        raise StarletteHTTPException(status_code=404)
    return summary
