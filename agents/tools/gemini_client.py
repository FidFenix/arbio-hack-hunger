"""Shared Gemini 2.5 Flash structured JSON helper for the Arbio multi-agent crew."""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from agents.config import get_agent_settings

log = logging.getLogger("arbio.gemini")

_genai_client = None


def _get_genai_client():
    global _genai_client
    if _genai_client is None:
        s = get_agent_settings()
        if not s.gemini_api_key:
            return None
        from google import genai

        _genai_client = genai.Client(api_key=s.gemini_api_key)
    return _genai_client


def call_gemini_json(
    system_prompt: str,
    user_payload: dict[str, Any],
    fallback: dict[str, Any],
    temperature: float = 0.2,
    extra_parts: list[Any] | None = None,
) -> dict[str, Any]:
    """Calls Gemini 2.5 Flash with JSON output mode (+ optional image/video/audio Parts)."""
    # Keep unit tests fast and deterministic
    if os.getenv("PYTEST_CURRENT_TEST"):
        return fallback

    client = _get_genai_client()
    if client is None:
        return fallback

    s = get_agent_settings()
    try:
        from google.genai import types

        text_part = json.dumps(user_payload, ensure_ascii=False, default=str)
        contents: Any = [text_part, *extra_parts] if extra_parts else text_part
        resp = client.models.generate_content(
            model=s.gemini_model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                temperature=temperature,
            ),
        )
        raw = (resp.text or "").strip()
        if not raw:
            return fallback
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
        return fallback
    except Exception as exc:
        log.warning("Gemini JSON call failed (%s); using deterministic fallback", exc)
        return fallback
