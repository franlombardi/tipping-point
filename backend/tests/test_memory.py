"""Profile memory: answers are remembered, reused, and can be edited or forgotten."""

import asyncio
from datetime import UTC, datetime

import httpx

from app.config import Settings
from app.orchestrator import execute_run
from app.runs import RunStore
from tests.fakes import INTAKE_WITH_QUESTIONS, MODELS, FakeProvider

SETTINGS = Settings(anthropic_api_key="", research_max_searches=3, max_researchers=4)
NOW = datetime(2026, 12, 1, tzinfo=UTC)


async def run_once(
    store: RunStore, provider: FakeProvider, answers: dict[str, str], remember: bool = True
) -> list[str]:
    run = store.create("Lease or buy an EV in Georgia?")
    task = asyncio.create_task(
        execute_run(run, provider=provider, models=MODELS, settings=SETTINGS, memory=store.db)
    )
    async with asyncio.timeout(5):
        while not run.waiting and not task.done():
            await asyncio.sleep(0)
        if run.waiting:
            assert run.submit_answers(answers, remember=remember)
        await task
    return [e.type for e in run.events]


def test_same_key_overwrites(store: RunStore) -> None:
    db = store.db
    db.save_fact(key="annual_miles", question="Miles?", answer="8,000", run_id=None, now=NOW)
    db.save_fact(key="annual_miles", question="Miles?", answer="12,000", run_id="r2", now=NOW)
    facts = db.list_facts()
    assert len(facts) == 1 and facts[0].answer == "12,000" and facts[0].source_run_id == "r2"


async def test_answers_are_saved_then_reused_without_asking_again(store: RunStore) -> None:
    await run_once(store, FakeProvider(), {"annual_miles": "Over 15,000"})
    [fact] = store.db.list_facts()
    assert (fact.key, fact.answer) == ("annual_miles", "Over 15,000")

    # Second run: intake reuses the fact (and, misbehaving, also asks again).
    second = FakeProvider(
        intake={**INTAKE_WITH_QUESTIONS, "used_facts": ["annual_miles", "made_up"]}
    )
    types = await run_once(store, second, {})
    intake_prompt = second.structured_calls[0]["prompt"]
    assert "[annual_miles]" in intake_prompt and "Over 15,000" in intake_prompt
    # Code drops the repeated question, so the run never pauses.
    assert "run.waiting" not in types and "memory.used" in types
    assert all("Over 15,000" in c["prompt"] for c in second.research_calls)


async def test_skipped_questions_save_nothing(store: RunStore) -> None:
    await run_once(store, FakeProvider(), {"annual_miles": "  "})
    assert store.db.list_facts() == []


async def test_answers_used_once_are_not_remembered(store: RunStore) -> None:
    provider = FakeProvider()
    await run_once(store, provider, {"annual_miles": "Over 15,000"}, remember=False)
    assert store.db.list_facts() == []
    assert all("Over 15,000" in c["prompt"] for c in provider.research_calls)


async def test_profile_api(client: httpx.AsyncClient, store: RunStore) -> None:
    store.db.save_fact(key="state", question="Which state?", answer="Georgia", run_id=None, now=NOW)
    store.db.save_fact(key="kids", question="Kids?", answer="2", run_id=None, now=NOW)
    facts = (await client.get("/profile")).json()
    assert {f["key"] for f in facts} == {"state", "kids"}
    assert facts[0]["updated_at"].endswith(("Z", "+00:00"))

    state = next(f for f in facts if f["key"] == "state")
    edited = await client.put(f"/profile/{state['id']}", json={"answer": "Ohio"})
    assert edited.json()["answer"] == "Ohio"
    assert (await client.put("/profile/999", json={"answer": "x"})).status_code == 404
    assert (await client.put(f"/profile/{state['id']}", json={"answer": ""})).status_code == 422

    assert (await client.delete(f"/profile/{state['id']}")).status_code == 204
    assert (await client.delete(f"/profile/{state['id']}")).status_code == 404
    assert (await client.delete("/profile")).json() == {"deleted": 1}
    assert (await client.get("/profile")).json() == []
