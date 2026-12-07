"""FastAPI entry point: start research runs and stream their events."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from anthropic import AsyncAnthropic
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app.agents.researcher import run_researcher
from app.config import get_models_config, get_settings
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import Provider
from app.runs import Run, RunStore

logger = logging.getLogger("decision_agent")

app = FastAPI(title="Decision Agent API", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

run_store = RunStore()
# Keep references to running tasks so they aren't garbage-collected mid-run.
_background_tasks: set[asyncio.Task[None]] = set()


@lru_cache
def get_provider() -> Provider:
    settings = get_settings()
    if not settings.anthropic_api_key:
        raise HTTPException(503, "ANTHROPIC_API_KEY is not set in backend/.env")
    return AnthropicProvider(
        AsyncAnthropic(api_key=settings.anthropic_api_key),
        get_models_config(),
        settings.model_preset,
    )


class RunRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class RunCreated(BaseModel):
    run_id: str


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


async def execute_run(run: Run, provider: Provider) -> None:
    settings = get_settings()
    await run.emit("run.started", question=run.question)
    try:
        await run_researcher(
            run,
            question=run.question,
            provider=provider,
            models=get_models_config(),
            max_searches=settings.research_max_searches,
        )
        await run.emit("run.finished")
    except Exception as exc:
        logger.exception("Run %s failed", run.id)
        await run.emit("run.failed", error=f"{type(exc).__name__}: {exc}")


@app.post("/runs", status_code=201)
async def create_run(
    request: RunRequest, provider: Annotated[Provider, Depends(get_provider)]
) -> RunCreated:
    run = run_store.create(request.question.strip())
    task = asyncio.create_task(execute_run(run, provider))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return RunCreated(run_id=run.id)


@app.get("/runs/{run_id}/events")
async def stream_run_events(run_id: str) -> EventSourceResponse:
    run = run_store.get(run_id)
    if run is None:
        raise HTTPException(404, "Run not found")

    async def events() -> AsyncIterator[dict[str, str]]:
        async for event in run.subscribe():
            yield {"event": event.type, "data": json.dumps(event.model_dump(mode="json"))}

    return EventSourceResponse(events())
