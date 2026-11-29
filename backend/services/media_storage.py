"""Media storage helper: uploads/reads guest & field images, videos, and audio via GCS (with /tmp fallback)."""
from __future__ import annotations

import logging
import mimetypes
import uuid
from pathlib import Path

from backend.config import get_settings

log = logging.getLogger("arbio.media")


def store_media_bytes(content: bytes, filename: str, content_type: str = "application/octet-stream") -> str:
    settings = get_settings()
    safe_name = f"{uuid.uuid4().hex}_{Path(filename).name}"
    bucket_name = (settings.gcs_media_bucket or "bucket_leito").strip()

    if bucket_name:
        try:
            from google.cloud import storage  # type: ignore

            client = storage.Client()
            bucket = client.bucket(bucket_name)
            blob = bucket.blob(f"intake/{safe_name}")
            blob.upload_from_string(content, content_type=content_type)
            return f"gs://{bucket_name}/intake/{safe_name}"
        except Exception as exc:
            log.warning("GCS upload to %s failed (%s); falling back to local storage", bucket_name, exc)

    upload_dir = Path(settings.local_upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / safe_name
    dest.write_bytes(content)
    return f"/uploads/{safe_name}"


def read_media_bytes(uri: str) -> tuple[bytes, str]:
    """Reads bytes and MIME type from gs://bucket/path or /uploads/file for browser streaming."""
    guessed_mime = mimetypes.guess_type(uri)[0] or "application/octet-stream"
    if uri.startswith("gs://"):
        without_scheme = uri[5:]
        bucket_name, _, blob_path = without_scheme.partition("/")
        from google.cloud import storage  # type: ignore

        client = storage.Client()
        blob = client.bucket(bucket_name).blob(blob_path)
        data = blob.download_as_bytes()
        mime = blob.content_type or guessed_mime
        return data, mime

    if uri.startswith("/uploads/"):
        local = Path(get_settings().local_upload_dir) / Path(uri).name
        if local.exists():
            return local.read_bytes(), guessed_mime

    raise FileNotFoundError(f"Media not found: {uri}")
