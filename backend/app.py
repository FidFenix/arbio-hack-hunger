"""Arbio FastAPI application factory."""
from __future__ import annotations

from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.config import get_settings
from backend.routes import dashboard, dispatch, guest, voice

settings = get_settings()
app = FastAPI(title="Arbio Operations & Multi-Agent Gateway", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

upload_path = Path(settings.local_upload_dir)
upload_path.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(upload_path)), name="uploads")

app.include_router(guest.router)
app.include_router(dashboard.router)
app.include_router(dispatch.router)
app.include_router(voice.router)


@app.get("/health")
def health():
    return {"status": "ok", "simulated_now": settings.simulated_now}
