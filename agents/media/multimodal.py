"""Gemini 2.5 Flash native multimodal helper (analyzes GCS/local video & picture URIs)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.config import get_agent_settings


def get_genai_client():
    from google import genai  # type: ignore

    s = get_agent_settings()
    if s.google_genai_use_vertexai:
        return genai.Client(vertexai=True, project=s.google_cloud_project, location=s.google_cloud_location)
    return genai.Client(api_key=s.gemini_api_key)


def build_media_parts(media_urls: list[str]) -> list[Any]:
    from google.genai import types  # type: ignore

    parts: list[Any] = []
    for url in media_urls:
        mime = "video/mp4" if url.lower().endswith((".mp4", ".mov")) else "image/jpeg"
        if url.startswith("gs://"):
            parts.append(types.Part.from_uri(file_uri=url, mime_type=mime))
        elif url.startswith("/uploads/"):
            local = Path("/tmp") / url.lstrip("/")
            if local.exists():
                parts.append(types.Part.from_bytes(data=local.read_bytes(), mime_type=mime))
    return parts
