"""FastAPI entry point: runs, clarifying answers, live and replayed events, profile memory,
and Keep track (saved decisions, re-checks and alerts)."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
from sse_starlette.sse import EventSourceResponse

from app.agents.writer import SourceRef
from app.config import get_models_config, get_settings
from app.db import CheckRow, Database, WatchRow, as_utc, make_engine
from app.engine.analysis import analyze
from app.engine.spec import Analysis, DecisionSpec
from app.engine.templates import TEMPLATES
from app.estimate import ProviderOption, options
from app.orchestrator import execute_run
from app.providers.factory import ProviderFactory, ProviderUnavailable, make_factory
from app.runs import RunEvent, RunStore
from app.scheduler import AlreadyChecking, Tracker
from app.share import NotShareable, render_share_page, share_filename, share_payload
from app.tracking import (
    SCHEDULES,
    NotWatchable,
    default_threshold,
    is_money,
    new_watch,
    winner_name,
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Start the Keep track scheduler with the server, stop it with the server."""
    task = None
    if get_settings().scheduler_enabled:
        task = asyncio.create_task(get_tracker().loop())
    yield
    if task is not None:
        task.cancel()


app = FastAPI(title="Tipping Point API", version="0.7.0", lifespan=lifespan)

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


@lru_cache
def get_tracker() -> Tracker:
    return Tracker(get_run_store(), get_provider(), get_models_config(), get_settings())


StoreDep = Annotated[RunStore, Depends(get_run_store)]
FactoryDep = Annotated[ProviderFactory, Depends(get_provider)]
TrackerDep = Annotated[Tracker, Depends(get_tracker)]


class RunRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    # Leave empty to use MODEL_PROVIDER and MODEL_PRESET from backend/.env.
    provider: str | None = Field(default=None, max_length=40)
    preset: str | None = Field(default=None, max_length=40)


class RunCreated(BaseModel):
    run_id: str


class AnswersRequest(BaseModel):
    answers: dict[str, Annotated[str, Field(max_length=500)]] = Field(max_length=10)
    remember: bool = Field(default=True, description="False: use the answers for this run only")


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
    if not run.submit_answers(request.answers, remember=request.remember):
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


@app.get("/runs/{run_id}/share")
def share_run(run_id: str, store: StoreDep) -> Response:
    """Download the decision as one web page with working sliders (no app needed to open it)."""
    events = store.stored_events(run_id)
    if events is None:
        raise HTTPException(404, "Run not found")
    try:
        payload = share_payload(events, datetime.now(UTC))
    except NotShareable as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(
        render_share_page(payload),
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{share_filename(payload)}"'},
    )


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


# Keep track ------------------------------------------------------------------------


class CheckOut(BaseModel):
    id: int
    watch_id: int
    run_id: str | None
    checked_at: datetime
    changes: list[dict[str, object]]
    winner: str | None
    margin: float
    flipped: bool
    alert: bool
    message: str
    seen: bool
    cost_usd: float
    error: str | None

    @classmethod
    def of(cls, row: CheckRow) -> "CheckOut":
        data = row.model_dump()
        data["changes"] = json.loads(row.changes)
        data["checked_at"] = as_utc(row.checked_at)
        return cls.model_validate(data)


class WatchOut(BaseModel):
    id: int
    run_id: str
    question: str
    title: str
    winner: str | None
    margin: float
    money: bool
    threshold: float
    every_days: int
    active: bool
    created_at: datetime
    next_check_at: datetime
    last_checked_at: datetime | None
    watched: list[dict[str, object]]  # the inputs each re-check researches, with values
    spec: DecisionSpec
    sources: list[SourceRef]
    checks: list[CheckOut]

    @classmethod
    def of(cls, row: WatchRow, checks: list[CheckRow]) -> "WatchOut":
        spec = DecisionSpec.model_validate_json(row.spec)
        keys = json.loads(row.keys)
        watched = [
            {"key": v.key, "label": v.label, "unit": v.unit, "value": v.value}
            for v in spec.variables
            if v.key in keys
        ]
        return cls(
            id=row.id or 0,
            run_id=row.run_id,
            question=row.question,
            title=row.title,
            winner=row.winner,
            margin=row.margin,
            money=row.money,
            threshold=row.threshold,
            every_days=row.every_days,
            active=row.active,
            created_at=as_utc(row.created_at),
            next_check_at=as_utc(row.next_check_at),
            last_checked_at=as_utc(row.last_checked_at) if row.last_checked_at else None,
            watched=watched,
            spec=spec,
            sources=[SourceRef.model_validate(x) for x in json.loads(row.sources)],
            checks=[CheckOut.of(c) for c in checks],
        )


class WatchRequest(BaseModel):
    run_id: str = Field(max_length=40)
    # The decision as it stands on screen (after moving sliders). Default: as the run built it.
    spec: DecisionSpec | None = None
    every_days: int = 7


class WatchUpdate(BaseModel):
    every_days: int | None = None
    active: bool | None = None
    threshold: float | None = Field(default=None, ge=0)


class ValuesUpdate(BaseModel):
    values: dict[str, float] = Field(max_length=30)


def _watch_out(store: RunStore, row: WatchRow) -> WatchOut:
    return WatchOut.of(row, store.db.list_checks(row.id or 0, limit=10))


def _get_watch(store: RunStore, watch_id: int) -> WatchRow:
    row = store.db.get_watch(watch_id)
    if row is None:
        raise HTTPException(404, "Saved decision not found")
    return row


def _check_schedule(every_days: int) -> None:
    if every_days not in SCHEDULES:
        raise HTTPException(422, f"every_days must be one of {list(SCHEDULES)}")


@app.get("/watches")
def list_watches(store: StoreDep) -> list[WatchOut]:
    return [_watch_out(store, w) for w in store.db.list_watches()]


@app.post("/watches", status_code=201)
def watch_decision(request: WatchRequest, store: StoreDep) -> WatchOut:
    """Keep track of a finished decision run."""
    _check_schedule(request.every_days)
    events = store.stored_events(request.run_id)
    if events is None:
        raise HTTPException(404, "Run not found")
    if store.db.watch_for_run(request.run_id) is not None:
        raise HTTPException(409, "You are already keeping track of this decision")
    decision = next((e for e in reversed(events) if e.type == "decision.ready"), None)
    if decision is None:
        raise HTTPException(422, "Only decisions with a model can be kept track of")
    started = next(e for e in events if e.type == "run.started")
    spec = request.spec or DecisionSpec.model_validate(decision.data["spec"])
    original = DecisionSpec.model_validate(decision.data["spec"])
    if spec.template != original.template or {v.key for v in spec.variables} != {
        v.key for v in original.variables
    }:
        raise HTTPException(422, "The decision model doesn't match this run")
    try:
        row = new_watch(
            run_id=request.run_id,
            question=str(started.data.get("question", "")),
            spec=spec,
            sources=[SourceRef.model_validate(x) for x in decision.data.get("sources", [])],
            setup={
                "provider": str(started.data.get("provider", "")),
                "preset": str(started.data.get("preset", "")),
            },
            now=datetime.now(UTC),
            every_days=request.every_days,
        )
    except NotWatchable as exc:
        raise HTTPException(422, str(exc)) from exc
    return _watch_out(store, store.db.add_watch(row))


@app.patch("/watches/{watch_id}")
def update_watch(watch_id: int, request: WatchUpdate, store: StoreDep) -> WatchOut:
    row = _get_watch(store, watch_id)
    if request.every_days is not None:
        _check_schedule(request.every_days)
        row.every_days = request.every_days
        row.next_check_at = (row.last_checked_at or row.created_at) + timedelta(
            days=request.every_days
        )
    if request.active is not None:
        row.active = request.active
    if request.threshold is not None:
        row.threshold = request.threshold
    return _watch_out(store, store.db.save_watch(row))


@app.put("/watches/{watch_id}/values")
def set_watch_values(watch_id: int, request: ValuesUpdate, store: StoreDep) -> WatchOut:
    """Correct the saved figures by hand. The saved answer is recomputed by the engine,
    so the next re-check compares against what you entered."""
    row = _get_watch(store, watch_id)
    spec = DecisionSpec.model_validate_json(row.spec)
    by_key = {v.key: v for v in spec.variables}
    unknown = set(request.values) - set(by_key)
    if unknown:
        raise HTTPException(422, f"Unknown inputs: {sorted(unknown)}")
    for key, value in request.values.items():
        var = by_key[key]
        var.value = value
        var.min, var.max = min(var.min, value), max(var.max, value)
        var.confidence = "user"  # the note stays: it says what the number covers
    ev = analyze(spec).evaluation
    row.spec = spec.model_dump_json()
    row.winner, row.margin = winner_name(spec, ev), ev.margin
    row.threshold = default_threshold(ev.margin, is_money(spec))
    return _watch_out(store, store.db.save_watch(row))


@app.delete("/watches/{watch_id}", status_code=204)
def stop_watching(watch_id: int, store: StoreDep) -> None:
    if not store.db.delete_watch(watch_id):
        raise HTTPException(404, "Saved decision not found")


@app.post("/watches/{watch_id}/check", status_code=202)
async def check_now(watch_id: int, store: StoreDep, tracker: TrackerDep) -> RunCreated:
    """Re-check now. Returns the run id, so the re-check can be watched on the map."""
    row = _get_watch(store, watch_id)
    try:
        run = tracker.start_check(row)
    except AlreadyChecking as exc:
        raise HTTPException(409, str(exc)) from exc
    except ProviderUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    return RunCreated(run_id=run.id)


class AlertOut(CheckOut):
    title: str


@app.get("/alerts")
def unseen_alerts(store: StoreDep) -> list[AlertOut]:
    titles = {w.id: w.title for w in store.db.list_watches()}
    return [
        AlertOut(**CheckOut.of(c).model_dump(), title=titles.get(c.watch_id, ""))
        for c in store.db.unseen_alerts()
    ]


@app.post("/alerts/seen")
def mark_alerts_seen(store: StoreDep) -> dict[str, int]:
    return {"seen": store.db.mark_alerts_seen()}
