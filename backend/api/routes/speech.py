"""Voice prompts: turn a short recording into search-box text."""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool

from auth.guest_quota import guest_voice_quota
from speech.transcription import (
    ALLOWED_AUDIO_TYPES,
    SPEECH_MAX_UPLOAD_BYTES,
    TranscriptionError,
    base_content_type,
    transcribe,
    transcription_available,
)

router = APIRouter()


@router.get("/status")
def speech_status():
    """Whether server-side transcription is available (the page falls back
    to the browser's own speech recognition when it is not)."""
    return {"transcription": transcription_available()}


@router.post("/transcribe", dependencies=[Depends(guest_voice_quota)])
async def transcribe_audio(audio: UploadFile = File(...)):
    if base_content_type(audio.content_type) not in ALLOWED_AUDIO_TYPES:
        raise HTTPException(status_code=415, detail="Unsupported audio format.")

    # Read at most one byte past the limit, so an oversized upload is
    # rejected without holding all of it in memory.
    data = await audio.read(SPEECH_MAX_UPLOAD_BYTES + 1)
    if len(data) > SPEECH_MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Recording is too long. Please keep it under two minutes.")

    try:
        text = await run_in_threadpool(transcribe, data, audio.content_type)
    except TranscriptionError as error:
        raise HTTPException(status_code=error.status, detail=str(error)) from error
    return {"text": text}
