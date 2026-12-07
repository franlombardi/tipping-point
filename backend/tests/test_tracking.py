"""Keep track: saved decisions, re-checks, the alert rule, the scheduler and the API."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.agents.updater import Update, apply_updates, updater_prompt
from app.agents.writer import SourceRef
from app.engine.analysis import analyze
from app.engine.spec import DecisionSpec
from app.runs import RunStore
from app.scheduler import Tracker
from app.tracking import (
    _sub_questions,
    choose_keys,
    compare,
    default_threshold,
    new_watch,
    winner_name,
)
from evals.grading import spec_from_values
from tests.fakes import FACT_CHECK, INTAKE_WITH_QUESTIONS, FakeProvider
from tests.test_memory import run_once

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
SOURCES = [SourceRef(id=1, url="https://a.gov", title="A", quotes=["$42,000"])]


def lease_spec(**values: float) -> DecisionSpec:
    spec = spec_from_values("lease_vs_buy", values)
    for v in spec.variables:
        v.confidence = "assumed"
    return spec


# -- The alert rule (plain code) -------------------------------------------------------


def test_a_flip_always_alerts_and_says_what_moved() -> None:
    old = lease_spec(purchase_price=30000)
    old_ev = analyze(old).evaluation
    new = lease_spec(purchase_price=60000)
    new_ev = analyze(new).evaluation
    assert old_ev.winner != new_ev.winner, "test needs a price that flips the answer"
    out = compare(
        old,
        new,
        old_winner=old.options[old_ev.winner],
        old_margin=old_ev.margin,
        new_eval=new_ev,
        threshold=1e9,  # even a huge threshold: a flip alerts
    )
    assert out.flipped and out.alert
    assert out.message.startswith("The answer changed:")
    assert "$30,000 → $60,000" in out.message
    assert [c.key for c in out.changes] == ["purchase_price"]


def test_small_moves_are_recorded_but_do_not_alert() -> None:
    old = lease_spec()
    ev = analyze(old).evaluation
    new = lease_spec(purchase_price=old.values()["purchase_price"] + 1)
    new_ev = analyze(new).evaluation
    winner = old.options[ev.winner]
    out = compare(old, new, old_winner=winner, old_margin=ev.margin, new_eval=new_ev, threshold=500)
    assert not out.flipped and not out.alert
    assert out.changes and "the answer holds" in out.message
    # The same move alerts when the gap threshold is tiny.
    out = compare(old, new, old_winner=winner, old_margin=ev.margin, new_eval=new_ev, threshold=0)
    assert out.alert and "still wins, but the gap moved" in out.message


def test_threshold_is_a_fifth_of_the_gap_with_a_floor() -> None:
    assert default_threshold(10_000, money=True) == 2000
    assert default_threshold(300, money=True) == 250
    assert default_threshold(40, money=False) == 8


def test_only_inputs_worth_rechecking_are_watched_most_sensitive_first() -> None:
    spec = lease_spec()
    for v in spec.variables:
        v.confidence = "user"  # you told us: never re-checked
        if v.key in ("purchase_price", "loan_rate", "sales_tax"):
            v.confidence, v.source_ids = "likely", [1]
        if v.key == "horizon_years":
            v.confidence = "uncertain"  # a guess about your plans, no source: nothing to research
    keys = choose_keys(spec, analyze(spec))
    assert set(keys) <= {"purchase_price", "loan_rate", "sales_tax"} and len(keys) <= 3
    assert "horizon_years" not in keys
    swings = [s.key for s in analyze(spec).sensitivity if s.key in keys]
    assert keys[: len(swings)] == swings


def test_nothing_confirmed_is_not_reported_as_nothing_changed() -> None:
    spec = lease_spec(purchase_price=30000)
    ev = analyze(spec).evaluation
    common = {"old_winner": winner_name(spec, ev), "old_margin": ev.margin, "new_eval": ev}
    found = compare(spec, spec, threshold=250, **common)
    assert found.message.startswith("No change: today's sources give the same figures")
    missing = compare(spec, spec, threshold=250, not_found=["Purchase price"], **common)
    assert missing.message.startswith("No confirmed new figures, so the saved answer stands")
    assert "No current, sourced figure found for: Purchase price." in missing.message
    assert not missing.alert and missing.not_found == ["Purchase price"]


def test_market_figures_are_watched_even_without_a_source() -> None:
    """A live run found today's refinance rate in uncited text: no source, but it is exactly
    the figure to re-check. Your own answers and plans are still never watched."""
    spec = spec_from_values("refinance", {"new_rate": 7.43, "loan_balance": 310000})
    for v in spec.variables:
        v.confidence = "user" if v.key in ("loan_balance", "current_rate") else "uncertain"
    keys = choose_keys(spec, analyze(spec))
    assert "new_rate" in keys
    assert not {"horizon_years", "loan_balance", "current_rate"} & set(keys)


def test_updates_need_a_real_source_and_a_watched_key() -> None:
    spec = lease_spec()
    touched = apply_updates(
        spec,
        ["purchase_price", "loan_rate"],
        [
            Update(key="purchase_price", value=31000, source_ids=[1], note="ok"),
            Update(key="loan_rate", value=9.9, source_ids=[77], note="invented source"),
            Update(key="lease_payment", value=1, source_ids=[1], note="not watched"),
        ],
        SOURCES,
    )
    assert [v.key for v in touched] == ["purchase_price"]
    assert spec.values()["purchase_price"] == 31000
    assert touched[0].confidence == "likely"


def test_a_decision_built_only_from_your_answers_cannot_be_watched() -> None:
    import pytest

    from app.tracking import NotWatchable

    spec = lease_spec()
    for v in spec.variables:
        v.confidence = "user"
    with pytest.raises(NotWatchable):
        new_watch(run_id="r", question="q", spec=spec, sources=[], setup={}, now=NOW)


# -- End to end with the scripted provider ----------------------------------------------


async def track_run(store: RunStore) -> None:
    provider = FakeProvider(intake={**INTAKE_WITH_QUESTIONS, "mode": "track"})
    await run_once(store, provider, {"annual_miles": "Over 15,000"})


async def test_a_track_question_builds_the_model_and_saves_a_watch(store: RunStore) -> None:
    await track_run(store)
    [watch] = store.db.list_watches()
    assert watch.next_check_at > watch.created_at
    keys = json.loads(watch.keys)
    assert "purchase_price" in keys and "annual_miles" not in keys  # you said it: not re-checked
    run_id = store.db.list_runs(1)[0].id
    created = [e for e in store.stored_events(run_id) or [] if e.type == "watch.created"]
    assert created and created[0].data["watch_id"] == watch.id


async def test_the_modeler_models_today_only_for_keep_track(store: RunStore) -> None:
    def modeler_prompt(provider: FakeProvider) -> str:
        return next(c["prompt"] for c in provider.structured_calls if c["output"] == "ModelDraft")

    track = FakeProvider(intake={**INTAKE_WITH_QUESTIONS, "mode": "track"})
    await run_once(store, track, {"annual_miles": "Over 15,000"})
    decide = FakeProvider()
    await run_once(store, decide, {"annual_miles": "Over 15,000"})
    assert "# Keep track" in modeler_prompt(track)
    assert "# Keep track" not in modeler_prompt(decide)


async def test_a_recheck_updates_the_saved_decision(store: RunStore, tracker: Tracker) -> None:
    await track_run(store)
    [watch] = store.db.list_watches()
    run = tracker.start_check(watch)
    check = await tracker.wait(run.id)
    assert check.error is None, check.error
    changes = json.loads(check.changes)
    assert [(c["key"], c["before"], c["after"]) for c in changes] == [
        ("purchase_price", 42000, 30000)
    ]
    saved = store.db.get_watch(watch.id or 0)
    assert saved is not None
    spec = DecisionSpec.model_validate_json(saved.spec)
    assert spec.values()["purchase_price"] == 30000
    assert spec.values()["annual_miles"] == 16000  # not watched: untouched
    # New sources are numbered after the old ones, and the source list keeps both in use.
    assert {s["id"] for s in json.loads(saved.sources)} >= {3}
    types = [e.type for e in run.events]
    assert types[0] == "run.started" and types[-1] == "run.finished"
    assert "decision.ready" in types and "recheck.result" in types
    result = next(e for e in run.events if e.type == "recheck.result").data
    assert check.alert == (
        result["flipped"] or abs(result["new_margin"] - result["old_margin"]) >= saved.threshold
    )
    assert store.db.get_run(run.id).mode == "recheck"  # type: ignore[union-attr]


async def test_a_figure_the_fact_checker_doubts_is_not_applied(store: RunStore) -> None:
    await track_run(store)
    [watch] = store.db.list_watches()
    doubtful = {
        "checks": [
            {**c, "verdict": "uncertain"} if c["key"] == "purchase_price" else c
            for c in FACT_CHECK["checks"]
        ]
    }
    provider = FakeProvider(outputs={"FactCheck": doubtful})
    tracker = Tracker(store, lambda c, p: provider, provider_models(), tracker_settings())
    run = tracker.start_check(watch)
    check = await tracker.wait(run.id)
    assert json.loads(check.changes) == []
    assert "Not applied (couldn't confirm): Purchase price" in check.message
    assert not check.alert


async def test_a_failed_recheck_keeps_the_answer_and_reschedules(store: RunStore) -> None:
    await track_run(store)
    [watch] = store.db.list_watches()
    provider = FakeProvider(fail_research_on=("current",))
    tracker = Tracker(store, lambda c, p: provider, provider_models(), tracker_settings())
    run = tracker.start_check(watch)
    check = await tracker.wait(run.id)
    assert check.error and "Every researcher failed" in check.error and not check.alert
    saved = store.db.get_watch(watch.id or 0)
    assert saved is not None and saved.winner == watch.winner
    assert saved.next_check_at.replace(tzinfo=UTC) > datetime.now(UTC)


async def test_scheduler_runs_due_checks_within_the_daily_budget(
    store: RunStore, tracker: Tracker
) -> None:
    await track_run(store)
    [watch] = store.db.list_watches()
    assert await tracker.run_due(datetime.now(UTC)) == []  # not due yet
    watch.next_check_at = datetime.now(UTC) - timedelta(minutes=1)
    store.db.save_watch(watch)
    tracker.settings.recheck_daily_budget_usd = 0.0
    assert await tracker.run_due() == []  # budget already spent
    tracker.settings.recheck_daily_budget_usd = 5.0
    [check] = await tracker.run_due()
    assert check.watch_id == watch.id
    assert await tracker.run_due() == []  # rescheduled a week out


def provider_models() -> Any:
    from tests.fakes import MODELS

    return MODELS


def tracker_settings() -> Any:
    from app.config import Settings

    return Settings(anthropic_api_key="", scheduler_enabled=False)


# -- API ----------------------------------------------------------------------------------


async def decide_run(store: RunStore) -> str:
    await run_once(store, FakeProvider(), {"annual_miles": "Over 15,000"})
    return store.db.list_runs(1)[0].id


async def test_watch_api(client: httpx.AsyncClient, store: RunStore, tracker: Tracker) -> None:
    run_id = await decide_run(store)
    created = await client.post("/watches", json={"run_id": run_id, "every_days": 30})
    assert created.status_code == 201, created.text
    watch = created.json()
    assert watch["every_days"] == 30 and watch["watched"] and watch["checks"] == []
    assert (await client.post("/watches", json={"run_id": run_id})).status_code == 409
    assert (await client.post("/watches", json={"run_id": "nope"})).status_code == 404
    bad = await client.post("/watches", json={"run_id": run_id, "every_days": 3})
    assert bad.status_code == 422

    wid = watch["id"]
    patched = await client.patch(f"/watches/{wid}", json={"every_days": 1, "active": False})
    assert patched.json()["every_days"] == 1 and patched.json()["active"] is False

    # Correct a saved figure by hand: the engine recomputes the saved answer.
    edited = await client.put(f"/watches/{wid}/values", json={"values": {"purchase_price": 60000}})
    assert edited.status_code == 200
    price = next(w for w in edited.json()["watched"] if w["key"] == "purchase_price")
    assert price["value"] == 60000
    unknown = await client.put(f"/watches/{wid}/values", json={"values": {"nope": 1}})
    assert unknown.status_code == 422

    # Re-check now: the fake finds $30,000 again, a big move from the $60,000 you entered.
    started = await client.post(f"/watches/{wid}/check")
    assert started.status_code == 202
    check = await tracker.wait(started.json()["run_id"])
    assert check.alert
    alerts = (await client.get("/alerts")).json()
    assert len(alerts) == 1 and alerts[0]["title"] and alerts[0]["changes"]
    assert (await client.post("/alerts/seen")).json() == {"seen": 1}
    assert (await client.get("/alerts")).json() == []

    listed = (await client.get("/watches")).json()
    assert listed[0]["checks"][0]["id"] == check.id

    assert (await client.delete(f"/watches/{wid}")).status_code == 204
    assert (await client.get("/watches")).json() == []


async def test_only_decisions_can_be_watched(client: httpx.AsyncClient, store: RunStore) -> None:
    understand = {**INTAKE_WITH_QUESTIONS, "mode": "understand", "questions": []}
    await run_once(store, FakeProvider(intake=understand), {})
    run_id = store.db.list_runs(1)[0].id
    assert (await client.post("/watches", json={"run_id": run_id})).status_code == 422


def test_recheck_questions_name_the_decision_and_what_the_figure_covers() -> None:
    spec = lease_spec(purchase_price=24695)
    spec.title = "Lease or buy a new Honda Civic"
    spec.options = ["Lease a 2027 Civic LX", "Buy a 2026 Civic LX"]
    price = next(v for v in spec.variables if v.key == "purchase_price")
    price.note = "MSRP of the LX sedan before destination."
    (question,) = _sub_questions(spec, ["purchase_price"], NOW)
    assert "Honda Civic" in question and "Buy a 2026 Civic LX" in question
    assert "MSRP of the LX sedan" in question and "$24,695" in question

    prompt = updater_prompt(spec, ["purchase_price"], "", "Re-check")
    assert "Buy a 2026 Civic LX" in prompt and "MSRP of the LX sedan" in prompt
