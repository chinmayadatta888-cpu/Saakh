import base64
import io
import json
import wave
from types import SimpleNamespace
from unittest.mock import Mock

FACTS = {
    "sold": [{"item": "meals", "quantity": 2, "unit_price": 50}],
    "spent": [{"item": "oil", "quantity": 1, "unit": "litre", "amount": 20}],
    "owed_to_me": [{"person": "Customer", "amount": 10}],
    "dues_paid": [],
}


def wav_bytes(seconds=1):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(22050)
        audio.writeframes(b"\0\0" * 22050 * seconds)
    return buffer.getvalue()


def fake_clients(*, transcript="Synthetic shop note", facts=None, completions=None):
    facts = facts or FACTS
    if completions is None:
        completions = [json.dumps(facts, ensure_ascii=False)]
    responses = [SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=25),
    ) for content in completions]
    stt_client = SimpleNamespace(speech_to_text=SimpleNamespace(
        transcribe=Mock(return_value=SimpleNamespace(transcript=transcript))
    ))
    extract_client = SimpleNamespace(chat=SimpleNamespace(
        completions=Mock(side_effect=responses)
    ))
    audio_b64 = base64.b64encode(wav_bytes(1)).decode("ascii")
    tts_client = SimpleNamespace(text_to_speech=SimpleNamespace(
        convert=Mock(return_value=SimpleNamespace(audios=[audio_b64]))
    ))
    return {"stt": stt_client, "extract": extract_client, "tts": tts_client}
