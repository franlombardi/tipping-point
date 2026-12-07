"""Run storage, replay and the HTTP API."""

import asyncio
import json

import httpx

from app.db import Database, make_engine
from app.runs import Run, RunStore


async def test_events_are_saved_and_replayed_from_the_database(store: RunStore) -> None:
    run = store.create("Lease or buy?")
    await run.emit("run.started", question=run.question)
    run.add_cost(0.25)
    await run.emit("cost.updated", "intake", cost_usd=0.25)
    await run.emit("intake.questions", mode="decide", questions=[])
    await run.emit("run.finished")

    stored = store.stored_events(run.id)
    assert stored is not None
    assert [e.type for e in stored] == [e.type for e in run.events]
    assert stored[1].data == {"cost_usd": 0.25}
    row = store.db.get_run(run.id)
    assert row is not None
    assert (row.status, row.mode, row.total_cost_usd) == ("finished", "decide", 0.25)


async def test_late_subscriber_gets_every_event() -> None:
    run = Run("anything")
    await run.emit("run.started")
    await run.emit("run.finished")
    assert [e.type async for e in run.subscribe()] == ["run.started", "run.finished"]


async def test_restart_marks_unfinished_runs_failed() -> None:
    db = Database(make_engine(None))
    first = RunStore(db)
    run = first.create("question")
    await run.emit("run.started")
    await run.emit("run.waiting")

    RunStore(db)  # the server starts again
    row = db.get_run(run.id)
    assert row is not None and row.status == "failed"
    assert db.load_events(run.id)[-1].type == "run.failed"


async def test_answers_only_accepted_while_waiting() -> None:
    run = Run("q")
    assert run.submit_answers({"a": "b"}) is False
    waiter = asyncio.create_task(run.wait_for_answers(timeout_s=5))
    await asyncio.sleep(0)
    assert run.submit_answers({"a": "b"}) is True
    assert await waiter == {"a": "b"}


async def test_unanswered_questions_time_out() -> None:
    run = Run("q")
    assert await run.wait_for_answers(timeout_s=0.01) is None


async def stream_types(client: httpx.AsyncClient, url: str) -> list[str]:
    found: list[str] = []
    async with asyncio.timeout(5), client.stream("GET", url) as response:
        async for line in response.aiter_lines():
            if line.startswith("data:"):
                found.append(json.loads(line[5:])["type"])
    return found


async def test_api_full_run_with_answers(client: httpx.AsyncClient, store: RunStore) -> None:
    created = await client.post("/runs", json={"question": "Lease or buy an EV in Georgia?"})
    assert created.status_code == 201
    run_id = created.json()["run_id"]

    async def answer_when_asked() -> None:
        run = store.get_live(run_id)
        assert run is not None
        while not run.waiting:
            await asyncio.sleep(0.01)
        response = await client.post(
            f"/runs/{run_id}/answers", json={"answers": {"annual_miles": "Over 15,000"}}
        )
        assert response.status_code == 202

    answering = asyncio.create_task(answer_when_asked())
    live = await stream_types(client, f"/runs/{run_id}/events")
    await answering
    assert live[0] == "run.started" and live[-1] == "run.finished"
    assert "answer.ready" in live

    # After the run ends it is served from SQLite, identically.
    await asyncio.sleep(0)
    assert store.get_live(run_id) is None
    assert await stream_types(client, f"/runs/{run_id}/events") == live

    runs = (await client.get("/runs")).json()
    assert runs[0]["id"] == run_id
    assert runs[0]["status"] == "finished"
    assert runs[0]["mode"] == "decide"
    assert runs[0]["total_cost_usd"] > 0


async def test_api_answers_for_unknown_run_is_404(client: httpx.AsyncClient) -> None:
    response = await client.post("/runs/nope/answers", json={"answers": {}})
    assert response.status_code == 404


async def test_api_answers_when_not_waiting_is_409(
    client: httpx.AsyncClient, store: RunStore
) -> None:
    run = store.create("q")
    response = await client.post(f"/runs/{run.id}/answers", json={"answers": {}})
    assert response.status_code == 409


async def test_api_rejects_too_short_question(client: httpx.AsyncClient) -> None:
    response = await client.post("/runs", json={"question": "hi"})
    assert response.status_code == 422


async def test_unknown_run_is_404(client: httpx.AsyncClient) -> None:
    response = await client.get("/runs/doesnotexist/events")
    assert response.status_code == 404
