"""FastAPI entry point. Agent endpoints arrive in phase 1."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_models_config, get_settings

app = FastAPI(title="Decision Agent API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, object]:
    """Liveness check. Reports configuration state without exposing secrets."""
    settings = get_settings()
    models = get_models_config()
    return {
        "status": "ok",
        "provider": settings.model_provider,
        "preset": settings.model_preset,
        "models": models.providers[settings.model_provider].presets.get(settings.model_preset, {}),
        "anthropic_key_configured": bool(settings.anthropic_api_key),
    }
