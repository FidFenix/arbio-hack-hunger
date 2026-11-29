"""Media storage helper: streams guest/field videos & photos to GCS (or /tmp/uploads locally)."""
from __future__ import annotations

import uuid
from pathlib import Path

from backend.config import get_settings


def store_media_bytes(content: bytes, filename: str, content_type: str = "application/octet-stream") -> str:
    settings = get_settings()
    safe_name = f"{uuid.uuid4().hex}_{Path(filename).name}"

    if settings.gcs_media_bucket:
        from google.cloud import storage  # type: ignore

        client = storage.Client()
        bucket = client.bucket(settings.gcs_media_bucket)
        blob = bucket.blob(f"intake/{safe_name}")
        blob.upload_from_string(content, content_type=content_type)
        return f"gs://{settings.gcs_media_bucket}/intake/{safe_name}"

    upload_dir = Path(settings.local_upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / safe_name
    dest.write_bytes(content)
    return f"/uploads/{safe_name}"
