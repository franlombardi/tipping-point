import asyncio
import json

import httpx
import pytest

from app.agents.researcher import run_researcher
from app.config import load_models_config
from app.main import app, execute_run, get_provider
from app.runs import Run
from tests.fakes import FakeProvider


async def test_researcher_emits_events_in_order() -> None:
    run = Run("Lease or buy an EV?")
    provider = FakeProvider()
    result = await run_researcher(
        run, question=run.question, provider=provider, models=load_models_config(), max_searches=4
    )
    types = [e.type for e in run.events]
    assert types == [
        "agent.started",
        "search.started",
        "search.results",
        "answer.delta",
        "answer.delta",
        "cost.updated",
        "agent.finished",
    ]
    assert provider.calls == [{"prompt": run.question, "tier": "fast", "max_searches": 4}]
    assert result.segments[1].citations[0].url == "https://www.irs.gov/credits"
    cost_event = run.events[5]
    # 10k in * $0.10/M + 1k out * $0.50/M + 2 searches * $0.01
    assert cost_event.data["cost_usd"] == pytest.approx(0.001 + 0.0005 + 0.02)


async def test_failed_provider_ends_run_with_failure_event() -> None:
    run = Run("anything")
    await execute_run(run, FakeProvider(fail=True))
    assert run.events[-1].type == "run.failed"
    assert "search backend exploded" in run.events[-1].data["error"]


async def test_late_subscriber_replays_all_events() -> None:
    run = Run("anything")
    await execute_run(run, FakeProvider())
    replayed = [e.type async for e in run.subscribe()]
    assert replayed[0] == "run.started"
    assert replayed[-1] == "run.finished"


async def test_api_creates_run_and_streams_events() -> None:
    app.dependency_overrides[get_provider] = FakeProvider
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post("/runs", json={"question": "Lease or buy an EV?"})
            assert created.status_code == 201
            run_id = created.json()["run_id"]

            types: list[str] = []
            async with asyncio.timeout(5):
                async with client.stream("GET", f"/runs/{run_id}/events") as response:
                    async for line in response.aiter_lines():
                        if line.startswith("data:"):
                            types.append(json.loads(line[5:])["type"])
            assert types[0] == "run.started"
            assert types[-1] == "run.finished"
    finally:
        app.dependency_overrides.clear()


async def test_api_rejects_too_short_question() -> None:
    app.dependency_overrides[get_provider] = FakeProvider
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/runs", json={"question": "hi"})
            assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


async def test_unknown_run_is_404() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/runs/doesnotexist/events")
        assert response.status_code == 404
