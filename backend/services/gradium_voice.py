"""Gradium Real-Time Voice API (STT & TTS) wrapper shared across Guest, Landlord & Field Worker."""
from __future__ import annotations

import base64
from typing import Any

from backend.config import get_settings


class GradiumVoiceService:
    """Thin wrapper over the Gradium Python SDK with graceful fallback when key is unset."""

    def __init__(self) -> None:
        self.api_key = get_settings().gradium_api_key

    async def transcribe_audio(self, audio_bytes: bytes, language: str = "en") -> dict[str, Any]:
        if not self.api_key:
            return {
                "provider": "gradium_stub",
                "language": language,
                "transcript": "",
                "warning": "GRADIUM_API_KEY not set; use text fallback or configure Gradium.",
            }
        import gradium  # type: ignore

        client = gradium.client.GradiumClient(api_key=self.api_key)
        stream = await client.stt_stream({"model_name": "default", "input_format": "pcm"})
        await stream.send_audio(audio_bytes)
        await stream.finish()
        chunks: list[str] = []
        async for msg in stream:
            if isinstance(msg, dict) and msg.get("text"):
                chunks.append(msg["text"])
        return {"provider": "gradium", "language": language, "transcript": " ".join(chunks).strip()}

    async def synthesize_speech(self, text: str, language: str = "en") -> dict[str, Any]:
        if not self.api_key:
            return {
                "provider": "gradium_stub",
                "language": language,
                "audio_base64": "",
                "warning": "GRADIUM_API_KEY not set; returning text-only reply.",
            }
        import gradium  # type: ignore

        client = gradium.client.GradiumClient(api_key=self.api_key)
        result = await client.tts(setup={"model_name": "default", "output_format": "wav"}, text=text)
        raw = getattr(result, "raw_data", b"")
        return {
            "provider": "gradium",
            "language": language,
            "audio_base64": base64.b64encode(raw).decode("ascii") if raw else "",
        }
