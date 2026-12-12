from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import speech as speech_routes
from speech import transcription
from speech.transcription import TranscriptionError, clean_transcript


def _client():
    app = FastAPI()
    app.include_router(speech_routes.router, prefix="/api/speech")
    return TestClient(app)


def test_clean_transcript_tidies_and_drops_silence_hallucinations():
    assert clean_transcript("  Fake news   detection with BERT. ") == "Fake news detection with BERT"
    assert clean_transcript("What is CNN?") == "What is CNN?"
    assert clean_transcript("Thank you.") == ""
    assert clean_transcript("Thanks for watching!") == ""
    assert clean_transcript("you") == ""
    assert clean_transcript("Results were inconclusive...") == "Results were inconclusive..."


def test_transcribe_returns_text(monkeypatch):
    monkeypatch.setattr(speech_routes, "transcribe", lambda data, content_type: "covid impact in india")
    response = _client().post(
        "/api/speech/transcribe",
        files={"audio": ("voice.webm", b"x" * 4000, "audio/webm;codecs=opus")},
    )
    assert response.status_code == 200
    assert response.json() == {"text": "covid impact in india"}


def test_transcribe_rejects_non_audio_and_oversized(monkeypatch):
    client = _client()
    assert client.post(
        "/api/speech/transcribe", files={"audio": ("notes.txt", b"hello", "text/plain")}
    ).status_code == 415

    monkeypatch.setattr(speech_routes, "SPEECH_MAX_UPLOAD_BYTES", 10)
    response = client.post(
        "/api/speech/transcribe", files={"audio": ("voice.webm", b"x" * 11, "audio/webm")}
    )
    assert response.status_code == 413


def test_transcribe_reports_provider_failure(monkeypatch):
    def fail(data, content_type):
        raise TranscriptionError("Voice transcription is temporarily unavailable.", status=503)

    monkeypatch.setattr(speech_routes, "transcribe", fail)
    response = _client().post(
        "/api/speech/transcribe", files={"audio": ("voice.ogg", b"x" * 4000, "audio/ogg")}
    )
    assert response.status_code == 503
    assert "unavailable" in response.json()["detail"]


def test_tiny_clip_is_treated_as_silence_without_calling_the_provider(monkeypatch):
    monkeypatch.setattr(transcription, "transcription_available", lambda: True)

    def no_network(*args, **kwargs):
        raise AssertionError("provider must not be called for an empty clip")

    monkeypatch.setattr(transcription.httpx, "Client", no_network)
    assert transcription.transcribe(b"x" * 100, "audio/webm") == ""


def test_status_reports_availability(monkeypatch):
    monkeypatch.setattr(speech_routes, "transcription_available", lambda: False)
    assert _client().get("/api/speech/status").json() == {"transcription": False}
