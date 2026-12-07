"""The full research team, end to end, with a scripted provider."""

import asyncio

import pytest

from app.agents.intake import IntakeResult
from app.config import Settings
from app.orchestrator import build_context, execute_run
from app.runs import Run, RunStore
from tests.fakes import INTAKE_WITH_QUESTIONS, MODELS, FakeProvider

SETTINGS = Settings(anthropic_api_key="", research_max_searches=3, max_researchers=4)


async def run_answering(run: Run, provider: FakeProvider, answers: dict[str, str]) -> None:
    """Run the team and answer the clarifying questions when asked."""
    task = asyncio.create_task(
        execute_run(run, provider=provider, models=MODELS, settings=SETTINGS)
    )
    async with asyncio.timeout(5):
        while not run.waiting and not task.done():
            await asyncio.sleep(0)
        if run.waiting:
            assert run.submit_answers(answers)
        await task


def types(run: Run) -> list[str]:
    return [e.type for e in run.events]


async def test_team_runs_in_order_and_pauses_for_answers(store: RunStore) -> None:
    run = store.create("Lease or buy an EV in Georgia?")
    provider = FakeProvider()
    await run_answering(run, provider, {"annual_miles": "Over 15,000"})

    t = types(run)
    assert t[:6] == [
        "run.started",
        "agent.started",  # intake
        "cost.updated",
        "agent.finished",
        "intake.questions",
        "run.waiting",
    ]
    assert t.index("intake.answered") < t.index("plan.ready") < t.index("answer.ready")
    assert t[-1] == "run.finished"
    started = [e.agent for e in run.events if e.type == "agent.started"]
    researchers = {a for a in started if a and a.startswith("researcher-")}
    assert researchers == {"researcher-1", "researcher-2", "researcher-3"}
    # The user's answer reaches every later agent.
    assert all("Over 15,000" in c["prompt"] for c in provider.research_calls)
    assert all(c["max_searches"] == 3 and c["tier"] == "fast" for c in provider.research_calls)
    # Each researcher is told what its teammates cover, so they don't search the same thing.
    first = provider.research_calls[0]["prompt"]
    teammates, own = first.split("Your sub-question:")
    assert "What does Georgia charge EV owners?" in teammates
    assert "What EV tax credit applies?" in own and "What EV tax credit applies?" not in teammates
    tiers = {c["output"]: c["tier"] for c in provider.structured_calls}
    assert tiers == {
        "IntakeResult": "balanced",
        "Plan": "balanced",
        "ModelDraft": "smart",
        "FactCheck": "balanced",
        "Advocacy": "balanced",
        "WrittenAnswer": "smart",
    }


async def test_run_cost_adds_up_every_call(store: RunStore) -> None:
    run = store.create("Lease or buy an EV in Georgia?")
    await run_answering(run, FakeProvider(), {})
    # Sonnet calls (intake, planner, fact-checker, advocate): 1k in * $2/M + 200 out * $10/M
    # = $0.004 each. 3 researchers on Haiku: $0.001 + $0.0005 + 2 searches * $0.01 = $0.0215
    # each. Opus calls (modeler, writer): 1k in * $4/M + 200 out * $20/M = $0.008 each.
    assert run.total_cost_usd == pytest.approx(0.004 * 4 + 0.0215 * 3 + 0.008 * 2)
    assert run.events[-1].data["total_cost_usd"] == run.total_cost_usd


async def test_no_questions_means_no_pause(store: RunStore) -> None:
    run = store.create("How does the Fed set interest rates?")
    provider = FakeProvider(intake={**INTAKE_WITH_QUESTIONS, "questions": []})
    await execute_run(run, provider=provider, models=MODELS, settings=SETTINGS)
    assert "run.waiting" not in types(run)
    assert types(run)[-1] == "run.finished"


async def test_skipping_questions_tells_agents_to_state_assumptions(store: RunStore) -> None:
    run = store.create("Lease or buy an EV in Georgia?")
    provider = FakeProvider()
    await run_answering(run, provider, {})
    answered = next(e for e in run.events if e.type == "intake.answered")
    assert answered.data["skipped"] is True
    assert "skipped the questions" in provider.research_calls[0]["prompt"]


async def test_one_failed_researcher_does_not_sink_the_run(store: RunStore) -> None:
    run = store.create("Lease or buy an EV in Georgia?")
    await run_answering(run, FakeProvider(fail_research_on=("lease terms",)), {})
    failed = [e for e in run.events if e.type == "agent.failed"]
    assert [e.agent for e in failed] == ["researcher-3"]
    assert types(run)[-1] == "run.finished"


async def test_run_fails_when_every_researcher_fails(store: RunStore) -> None:
    run = store.create("Lease or buy an EV in Georgia?")
    await run_answering(run, FakeProvider(fail_research_on=("credit", "Georgia", "lease")), {})
    assert run.events[-1].type == "run.failed"
    assert "Every researcher failed" in run.events[-1].data["error"]


async def test_budget_cap_stops_the_run_before_research(store: RunStore) -> None:
    run = store.create("Lease or buy an EV in Georgia?")
    run.budget_usd = 0.005  # intake + planner cost $0.008
    provider = FakeProvider()
    await run_answering(run, provider, {})
    assert run.events[-1].type == "run.failed"
    assert "budget" in run.events[-1].data["error"]
    assert provider.research_calls == []


async def test_answer_has_no_invented_citations(store: RunStore) -> None:
    run = store.create("Lease or buy an EV in Georgia?")
    await run_answering(run, FakeProvider(), {})
    answer = next(e for e in run.events if e.type == "answer.ready").data
    assert answer["unsupported_citations"] == 1  # the writer's made-up [S99]
    assert answer["uncited_points"] == 1
    cited = [
        sid for s in answer["answer"]["sections"] for p in s["points"] for sid in p["source_ids"]
    ]
    assert set(cited) <= {s["id"] for s in answer["sources"]}


def test_context_includes_answers_and_sensitivity() -> None:
    intake = IntakeResult.model_validate(
        {**INTAKE_WITH_QUESTIONS, "sensitive": True, "sensitive_reason": "large purchase"}
    )
    context = build_context("Lease or buy?", intake, {"annual_miles": "Over 15,000"})
    assert "Mode: decide" in context
    assert "Inform, don't decide" in context
    assert "About how many miles do you drive a year? -> Over 15,000" in context
