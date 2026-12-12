"""Speech-to-text for voice prompts in the search bar.

The browser records a short clip (MediaRecorder) and posts it here; it is
transcribed with Whisper on Groq, using the same Groq keys (and key
rotation) as summarization. The text goes back into the search box for the
user to review; nothing is searched automatically.

Audio is held in memory only for the request and is never stored.
"""

import os
import re

import httpx
from dotenv import load_dotenv

from key_pool import KeyPool, MASK, env_keys

load_dotenv()

GROQ_TRANSCRIPTION_URL = "https://api.groq.com/openai/v1/audio/transcriptions"


def _env_bool(name, default):
    return os.getenv(name, str(default)).strip().lower() not in ("0", "false", "no", "off")


def _env_float(name, default):
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return float(default)


SPEECH_ENABLED = _env_bool("SPEECH_TRANSCRIPTION_ENABLED", True)
SPEECH_MODEL = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo").strip()
# Whisper language hint: "en" by default (the library is English research);
# "auto" lets Whisper detect it, which misfires on short accented clips.
SPEECH_LANGUAGE = os.getenv("SPEECH_LANGUAGE", "en").strip().lower()
SPEECH_MAX_UPLOAD_BYTES = int(_env_float("SPEECH_MAX_UPLOAD_MB", 10) * 1024 * 1024)
SPEECH_MIN_UPLOAD_BYTES = 1500
SPEECH_TIMEOUT_SECONDS = _env_float("SPEECH_TIMEOUT_SECONDS", 30)

GROQ_KEY_POOL = KeyPool(env_keys("GROQ_API_KEY"))

# Biases Whisper toward how researchers phrase questions and spell terms.
_PROMPT = (
    "A researcher asks a question to search a library of academic papers, "
    "e.g. about machine learning, COVID-19, deep learning, CNN, BERT, "
    "dysarthria, fake news detection or healthcare."
)

# What Whisper tends to "hear" in silence or noise.
_SILENCE_PHRASES = {
    "", "you", "thank you", "thanks", "thank you very much", "thanks for watching",
    "thank you for watching", "bye", "okay", "ok", "so", "uh", "um", "hmm",
    "subtitles by the amaraorg community", "please subscribe",
}

ALLOWED_AUDIO_TYPES = (
    "audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/mp3",
    "audio/wav", "audio/x-wav", "audio/m4a", "audio/x-m4a", "audio/aac",
    "video/webm",  # some browsers label audio-only WebM recordings as video
)

_EXTENSIONS = {
    "audio/webm": "webm", "video/webm": "webm", "audio/ogg": "ogg",
    "audio/mp4": "m4a", "audio/m4a": "m4a", "audio/x-m4a": "m4a",
    "audio/aac": "m4a", "audio/mpeg": "mp3", "audio/mp3": "mp3",
    "audio/wav": "wav", "audio/x-wav": "wav",
}


class TranscriptionError(Exception):
    """Transcription failed; ``status`` is the HTTP status to report."""

    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def transcription_available():
    return bool(SPEECH_ENABLED and GROQ_KEY_POOL)


def base_content_type(content_type):
    return (content_type or "").split(";")[0].strip().lower()


def clean_transcript(text):
    """Tidy Whisper output for the search box; "" when it heard nothing."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    key = re.sub(r"[^a-z ]", "", text.lower()).strip()
    if key in _SILENCE_PHRASES:
        return ""
    # A spoken question often ends with a full stop; a search box does not.
    if text.endswith(".") and not text.endswith("..."):
        text = text[:-1].rstrip()
    return text


def transcribe(audio, content_type):
    """Transcribe one clip. Returns the cleaned text ("" if no speech)."""
    if not transcription_available():
        raise TranscriptionError("Voice input is not configured on the server.", status=503)
    if len(audio) < SPEECH_MIN_UPLOAD_BYTES:
        return ""

    kind = base_content_type(content_type)
    filename = f"voice.{_EXTENSIONS.get(kind, 'webm')}"
    data = {
        "model": SPEECH_MODEL,
        "response_format": "json",
        "temperature": "0",
        "prompt": _PROMPT,
    }
    if SPEECH_LANGUAGE and SPEECH_LANGUAGE != "auto":
        data["language"] = SPEECH_LANGUAGE

    last_error = None
    for _ in range(len(GROQ_KEY_POOL)):
        key = GROQ_KEY_POOL.next()
        if not key:
            break
        try:
            with httpx.Client(timeout=SPEECH_TIMEOUT_SECONDS) as client:
                response = client.post(
                    GROQ_TRANSCRIPTION_URL,
                    headers={"Authorization": f"Bearer {key}"},
                    data=data,
                    files={"file": (filename, audio, kind or "audio/webm")},
                )
            if response.status_code == 400:
                # The clip itself is unusable (corrupt, unsupported); another
                # key will not help.
                print(f"[SPEECH] Groq rejected the audio: {response.text[:200]}")
                raise TranscriptionError("The recording could not be read. Please try again.", status=422)
            response.raise_for_status()
            return clean_transcript(response.json().get("text"))
        except TranscriptionError:
            raise
        except Exception as error:  # noqa: BLE001 - rotate to the next key
            last_error = error
            print(f"[SPEECH] {MASK(key)} {SPEECH_MODEL}: {type(error).__name__}")
            GROQ_KEY_POOL.mark_failed(key, error)

    if last_error is not None:
        print(f"[SPEECH] All keys failed: {type(last_error).__name__}: {last_error}")
    raise TranscriptionError("Voice transcription is temporarily unavailable. Please try again.", status=503)
