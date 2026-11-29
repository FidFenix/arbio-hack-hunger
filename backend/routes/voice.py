"""Gradium real-time voice proxy routes (STT & TTS) for Guest, Landlord & Field Worker."""
from __future__ import annotations

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel

from backend.services.gradium_voice import GradiumVoiceService

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])
_voice = GradiumVoiceService()


class TTSRequest(BaseModel):
    text: str
    language: str = "en"


@router.post("/stt")
async def speech_to_text(language: str = Form("en"), audio: UploadFile = File(...)):
    raw = await audio.read()
    return await _voice.transcribe_audio(raw, language=language)


@router.post("/tts")
async def text_to_speech(req: TTSRequest):
    return await _voice.synthesize_speech(req.text, language=req.language)
