"""FastAPI entry point: start runs, answer clarifying questions, stream and replay events."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
from sse_starlette.sse import EventSourceResponse

from app.config import get_models_config, get_settings
from app.db import Database, as_utc, make_engine
from app.engine.analysis import analyze
from app.engine.spec import Analysis, DecisionSpec
from app.engine.templates import TEMPLATES
from app.estimate import ProviderOption, options
from app.orchestrator import execute_run
from app.providers.factory import ProviderFactory, ProviderUnavailable, make_factory
from app.runs import RunEvent, RunStore

app = FastAPI(title="Decision Agent API", version="0.5.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Keep references to running tasks so they aren't garbage-collected mid-run.
_background_tasks: set[asyncio.Task[None]] = set()

# Replays play back at this multiple of real speed, with long pauses capped.
REPLAY_SPEEDUP = 3.0
REPLAY_MAX_GAP_S = 1.0


@lru_cache
def get_run_store() -> RunStore:
    settings = get_settings()
    return RunStore(Database(make_engine(settings.database_path)), settings.run_budget_usd)


@lru_cache
def get_provider() -> ProviderFactory:
    """Builds the provider for a run: (provider choice, preset) -> Provider."""
    return make_factory(get_settings(), get_models_config())


StoreDep = Annotated[RunStore, Depends(get_run_store)]
FactoryDep = Annotated[ProviderFactory, Depends(get_provider)]


class RunRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    # Leave empty to use MODEL_PROVIDER and MODEL_PRESET from backend/.env.
    provider: str | None = Field(default=None, max_length=40)
    preset: str | None = Field(default=None, max_length=40)


class RunCreated(BaseModel):
    run_id: str


class AnswersRequest(BaseModel):
    answers: dict[str, Annotated[str, Field(max_length=500)]] = Field(max_length=10)


class RunSummary(BaseModel):
    id: str
    question: str
    created_at: datetime
    status: str
    mode: str | None
    total_cost_usd: float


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
        "openai_key_configured": bool(settings.openai_api_key),
    }


@app.get("/options")
def provider_options() -> dict[str, object]:
    """Provider choices and presets for the settings screen, each with an estimated cost."""
    settings = get_settings()
    keys = {"anthropic": bool(settings.anthropic_api_key), "openai": bool(settings.openai_api_key)}
    choices: list[ProviderOption] = options(get_models_config(), keys)
    return {
        "default_provider": settings.model_provider,
        "default_preset": settings.model_preset,
        "choices": [c.model_dump() for c in choices],
    }


@app.post("/runs", status_code=201)
async def create_run(request: RunRequest, store: StoreDep, factory: FactoryDep) -> RunCreated:
    settings = get_settings()
    choice = request.provider or settings.model_provider
    preset = request.preset or settings.model_preset
    try:
        provider = factory(choice, preset)
    except ProviderUnavailable as exc:
        raise HTTPException(503 if "not set" in str(exc) else 422, str(exc)) from exc
    run = store.create(request.question.strip())
    task = asyncio.create_task(
        execute_run(
            run,
            provider=provider,
            models=get_models_config(),
            settings=settings,
            setup={"provider": choice, "preset": preset},
            memory=store.db,
        )
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    task.add_done_callback(lambda _: store.finish(run.id))
    return RunCreated(run_id=run.id)


@app.get("/runs")
def list_runs(store: StoreDep) -> list[RunSummary]:
    return [RunSummary.model_validate(row, from_attributes=True) for row in store.db.list_runs()]


@app.post("/runs/{run_id}/answers", status_code=202)
def answer_questions(run_id: str, request: AnswersRequest, store: StoreDep) -> dict[str, bool]:
    run = store.get_live(run_id)
    if run is None:
        raise HTTPException(404, "Run not found or already finished")
    if not run.submit_answers(request.answers):
        raise HTTPException(409, "This run is not waiting for answers")
    return {"accepted": True}


class ProfileFactOut(BaseModel):
    id: int
    key: str
    question: str
    answer: str
    source_run_id: str | None
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def utc(cls, ts: datetime) -> datetime:
        return as_utc(ts)


class FactUpdate(BaseModel):
    answer: str = Field(min_length=1, max_length=500)


@app.get("/profile")
def list_profile(store: StoreDep) -> list[ProfileFactOut]:
    """What the agent remembers about you, newest first."""
    return [ProfileFactOut.model_validate(f, from_attributes=True) for f in store.db.list_facts()]


@app.put("/profile/{fact_id}")
def update_profile_fact(fact_id: int, request: FactUpdate, store: StoreDep) -> ProfileFactOut:
    row = store.db.update_fact(fact_id, request.answer.strip(), datetime.now(UTC))
    if row is None:
        raise HTTPException(404, "Fact not found")
    return ProfileFactOut.model_validate(row, from_attributes=True)


@app.delete("/profile/{fact_id}", status_code=204)
def delete_profile_fact(fact_id: int, store: StoreDep) -> None:
    if not store.db.delete_fact(fact_id):
        raise HTTPException(404, "Fact not found")


@app.delete("/profile")
def forget_everything(store: StoreDep) -> dict[str, int]:
    return {"deleted": store.db.delete_all_facts()}


@app.post("/recompute")
def recompute(spec: DecisionSpec) -> Analysis:
    """Re-run the decision engine with new slider values. Pure code: fast and free."""
    template = TEMPLATES.get(spec.template)
    if template is None:
        raise HTTPException(422, f"Unknown template {spec.template!r}")
    if not template.dynamic:
        missing = {d.key for d in template.var_defs} - set(spec.values())
        if missing:
            raise HTTPException(422, f"Missing inputs: {sorted(missing)}")
    return analyze(spec)


def sse(event: RunEvent) -> dict[str, str]:
    return {"event": event.type, "data": json.dumps(event.model_dump(mode="json"))}


@app.get("/runs/{run_id}/events")
async def stream_run_events(
    run_id: str, store: StoreDep, replay: bool = False
) -> EventSourceResponse:
    """Live runs stream as they happen. Finished runs come from SQLite.

    With replay=true a finished run plays back with its original rhythm (sped up),
    so the thinking map rebuilds itself step by step.
    """
    live = store.get_live(run_id)
    if live is not None:

        async def live_events() -> AsyncIterator[dict[str, str]]:
            async for event in live.subscribe():
                yield sse(event)

        return EventSourceResponse(live_events())

    stored = store.stored_events(run_id)
    if stored is None:
        raise HTTPException(404, "Run not found")

    async def stored_events() -> AsyncIterator[dict[str, str]]:
        previous = stored[0].ts if stored else None
        for event in stored:
            if replay and previous is not None:
                gap = (event.ts - previous).total_seconds() / REPLAY_SPEEDUP
                await asyncio.sleep(min(max(gap, 0.0), REPLAY_MAX_GAP_S))
            previous = event.ts
            yield sse(event)

    return EventSourceResponse(stored_events())
