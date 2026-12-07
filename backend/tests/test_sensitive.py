"""Sensitive topics: inform, don't decide."""

from typing import Any

import pytest

from app.runs import RunStore
from tests.fakes import INTAKE_WITH_QUESTIONS, FakeProvider
from tests.test_memory import run_once


def sensitive_intake(kind: str) -> dict[str, Any]:
    return {
        **INTAKE_WITH_QUESTIONS,
        "sensitive": kind != "none",
        "sensitive_kind": kind,
        "sensitive_reason": "" if kind == "none" else f"{kind} question",
    }


@pytest.mark.parametrize("kind", ["health", "legal"])
async def test_health_and_legal_skip_the_decision_model(store: RunStore, kind: str) -> None:
    provider = FakeProvider(intake=sensitive_intake(kind))
    run_types = await run_once(store, provider, {"annual_miles": "Over 15,000"})
    outputs = [c["output"] for c in provider.structured_calls]
    # No model, no fact-check, no devil's advocate: nothing that picks a winner.
    assert "ModelDraft" not in outputs and "Advocacy" not in outputs
    assert "decision.ready" not in run_types
    writer = next(c for c in provider.structured_calls if c["output"] == "WrittenAnswer")
    assert "Inform, don't decide" in writer["system"]
    assert "Inform, don't decide" in writer["prompt"]  # the context says so too
    final = last_answer(store)
    assert final["inform_only"] is True
    assert store.db.list_facts() == []  # health and legal answers are not remembered
    assert final["answer"]["professional_questions"] == ["Ask a tax adviser about credits."]


async def test_money_keeps_the_model_but_frames_it_as_information(store: RunStore) -> None:
    provider = FakeProvider(intake=sensitive_intake("money"))
    run_types = await run_once(store, provider, {"annual_miles": "Over 15,000"})
    assert "decision.ready" in run_types
    writer = next(c for c in provider.structured_calls if c["output"] == "WrittenAnswer")
    assert "the numbers favor" in writer["system"]
    assert last_answer(store)["inform_only"] is True
    assert [f.key for f in store.db.list_facts()] == ["annual_miles"]


async def test_ordinary_questions_get_no_professional_questions(store: RunStore) -> None:
    provider = FakeProvider(intake=sensitive_intake("none"))
    await run_once(store, provider, {"annual_miles": "Over 15,000"})
    final = last_answer(store)
    assert final["inform_only"] is False
    assert final["answer"]["professional_questions"] == []


async def test_a_named_kind_always_counts_as_sensitive(store: RunStore) -> None:
    provider = FakeProvider(intake={**sensitive_intake("health"), "sensitive": False})
    await run_once(store, provider, {})
    intake = next(e for e in store_events(store) if e.type == "intake.questions")
    assert intake.data["sensitive"] is True


def store_events(store: RunStore) -> list[Any]:
    run_id = store.db.list_runs(1)[0].id
    return store.stored_events(run_id) or []


def last_answer(store: RunStore) -> dict[str, Any]:
    return next(e.data for e in reversed(store_events(store)) if e.type == "answer.ready")
