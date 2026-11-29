"""Gemini 2.5 Flash native multimodal helper (loads GCS/local images, videos, and audio into Parts)."""
from __future__ import annotations

import logging
import mimetypes
from pathlib import Path
from typing import Any

from agents.config import get_agent_settings

log = logging.getLogger("arbio.multimodal")

MAX_INLINE_BYTES = 18 * 1024 * 1024  # 18 MB safety cap per attachment


def _guess_mime(url: str) -> str:
    lower = url.lower()
    if lower.endswith((".mp4", ".m4v")):
        return "video/mp4"
    if lower.endswith(".mov"):
        return "video/quicktime"
    if lower.endswith(".m4a"):
        return "audio/mp4"
    if lower.endswith(".wav"):
        return "audio/wav"
    if lower.endswith(".mp3"):
        return "audio/mpeg"
    if lower.endswith(".webm"):
        return "audio/webm"
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".webp"):
        return "image/webp"
    return mimetypes.guess_type(url)[0] or "image/jpeg"


def get_genai_client():
    from google import genai  # type: ignore

    s = get_agent_settings()
    if s.google_genai_use_vertexai:
        return genai.Client(vertexai=True, project=s.google_cloud_project, location=s.google_cloud_location)
    return genai.Client(api_key=s.gemini_api_key)


def build_media_parts(media_urls: list[str]) -> list[Any]:
    """Downloads gs:// or local media (images, videos, audio) and converts to Gemini Part.from_bytes."""
    from google.genai import types  # type: ignore

    parts: list[Any] = []
    for url in media_urls[-4:]:  # cap to latest 4 attachments per case
        if not url:
            continue
        mime = _guess_mime(url)
        try:
            if url.startswith("gs://"):
                without_scheme = url[5:]
                bucket_name, _, blob_path = without_scheme.partition("/")
                from google.cloud import storage  # type: ignore

                client = storage.Client()
                blob = client.bucket(bucket_name).blob(blob_path)
                data = blob.download_as_bytes()
                if len(data) <= MAX_INLINE_BYTES:
                    parts.append(types.Part.from_bytes(data=data, mime_type=blob.content_type or mime))
            elif url.startswith("/uploads/"):
                local = Path("/tmp") / url.lstrip("/")
                if local.exists():
                    data = local.read_bytes()
                    if len(data) <= MAX_INLINE_BYTES:
                        parts.append(types.Part.from_bytes(data=data, mime_type=mime))
        except Exception as exc:
            log.warning("Failed to load media %s for Gemini: %s", url, exc)
    return parts
