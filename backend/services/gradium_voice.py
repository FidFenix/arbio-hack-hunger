"""Gradium Real-Time Voice API (STT & TTS) wrapper shared across Guest, Landlord & Field Worker."""
from __future__ import annotations

import base64
import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from backend.config import get_settings

log = logging.getLogger("arbio.voice")


def _to_wav_bytes(audio_bytes: bytes) -> bytes:
    """Convert any mobile/browser audio (.m4a, .webm, .ogg, .mp4) into 24kHz mono WAV via ffmpeg."""
    if audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        return audio_bytes
    with tempfile.NamedTemporaryFile(suffix=".audio", delete=True) as tmp_in:
        tmp_in.write(audio_bytes)
        tmp_in.flush()
        proc = subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", tmp_in.name,
                "-ac", "1", "-ar", "24000", "-f", "wav", "pipe:1",
            ],
            capture_output=True,
            check=True,
            timeout=20,
        )
        return proc.stdout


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
        try:
            import gradium  # type: ignore

            wav_bytes = _to_wav_bytes(audio_bytes)

            async def _audio_gen():
                chunk_size = 16384
                for i in range(0, len(wav_bytes), chunk_size):
                    yield wav_bytes[i : i + chunk_size]

            lang = (language or "en").strip().lower()[:2]
            if lang not in {"en", "de", "fr", "es", "pt"}:
                lang = "en"

            client = gradium.client.GradiumClient(api_key=self.api_key)
            stream = await client.stt_stream(
                {
                    "model_name": "default",
                    "input_format": "wav",
                    "json_config": {"language": lang},
                },
                _audio_gen(),
            )
            chunks: list[str] = []
            async for seg in stream.iter_text():
                text = getattr(seg, "text", None) or (seg.get("text") if isinstance(seg, dict) else "")
                if text:
                    chunks.append(str(text))
            transcript = " ".join(chunks).strip()
            return {"provider": "gradium", "language": language, "transcript": transcript}
        except Exception as exc:
            log.warning("Gradium STT error: %s", exc)
            return {
                "provider": "gradium",
                "language": language,
                "transcript": "",
                "warning": f"Gradium STT failed: {exc}",
            }

    async def synthesize_speech(self, text: str, language: str = "en") -> dict[str, Any]:
        if not self.api_key:
            return {
                "provider": "gradium_stub",
                "language": language,
                "audio_base64": "",
                "warning": "GRADIUM_API_KEY not set; returning text-only reply.",
            }
        try:
            import gradium  # type: ignore

            client = gradium.client.GradiumClient(api_key=self.api_key)
            result = await client.tts(setup={"model_name": "default", "output_format": "wav"}, text=text)
            raw = getattr(result, "raw_data", b"")
            return {
                "provider": "gradium",
                "language": language,
                "audio_base64": base64.b64encode(raw).decode("ascii") if raw else "",
            }
        except Exception as exc:
            log.warning("Gradium TTS error: %s", exc)
            return {"provider": "gradium", "language": language, "audio_base64": "", "warning": str(exc)}
