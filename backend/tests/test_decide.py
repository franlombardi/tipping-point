"""Decide mode: validating the modeler, applying fact-checks, the full flow and /recompute."""

import httpx

from app.agents.fact_checker import FactCheck, apply_checks
from app.agents.modeler import ModelDraft, build_spec
from app.agents.writer import SourceRef
from app.config import Settings
from app.orchestrator import execute_run
from app.runs import Run, RunStore
from tests.fakes import FACT_CHECK, INTAKE_WITH_QUESTIONS, MODEL_DRAFT, MODELS, FakeProvider

SOURCES = [
    SourceRef(id=1, url="https://a.gov", title="A", quotes=["Price $42,000"]),
    SourceRef(id=2, url="https://b.gov", title="B", quotes=["TAVT is 7%"]),
]


def built():
    return build_spec(ModelDraft.model_validate(MODEL_DRAFT), SOURCES)


def test_build_spec_validates_the_modelers_draft() -> None:
    spec, warnings = built()
    by_key = {v.key: v for v in spec.variables}
    assert spec.template == "lease_vs_buy" and spec.options == ["Lease", "Buy"]
    # Every template input exists, even ones the modeler skipped.
    assert len(spec.variables) == 14
    assert by_key["purchase_price"].confidence == "likely"
    assert by_key["annual_miles"].confidence == "user"
    assert by_key["loan_rate"].confidence == "assumed"
    assert "not researched" in by_key["loan_rate"].note
    # Invented source numbers are removed; unknown inputs are dropped.
    assert by_key["sales_tax"].source_ids == [2]
    assert "Removed invented source numbers from sales_tax" in warnings
    assert "Ignored unknown input 'bogus'" in warnings


def test_out_of_range_value_widens_the_slider() -> None:
    draft = ModelDraft.model_validate(
        {
            **MODEL_DRAFT,
            "inputs": [
                {
                    "key": "purchase_price",
                    "value": 250_000,
                    "basis": "user",
                    "source_ids": [],
                    "note": "A supercar.",
                }
            ],
        }
    )
    spec, _ = build_spec(draft, SOURCES)
    price = next(v for v in spec.variables if v.key == "purchase_price")
    assert (price.value, price.max) == (250_000, 250_000)


def test_sourced_value_without_valid_sources_is_uncertain() -> None:
    draft = ModelDraft.model_validate(
        {
            **MODEL_DRAFT,
            "inputs": [
                {
                    "key": "loan_rate",
                    "value": 5,
                    "basis": "sourced",
                    "source_ids": [77],
                    "note": "?",
                }
            ],
        }
    )
    spec, _ = build_spec(draft, SOURCES)
    rate = next(v for v in spec.variables if v.key == "loan_rate")
    assert (rate.confidence, rate.source_ids) == ("uncertain", [])


def test_fact_checks_update_confidence_and_apply_backed_corrections() -> None:
    spec, _ = built()
    applied = apply_checks(spec, FactCheck.model_validate(FACT_CHECK).checks, SOURCES)
    by_key = {v.key: v for v in spec.variables}
    assert by_key["purchase_price"].confidence == "verified"
    assert by_key["sales_tax"].value == 7.0
    assert "Corrected by the fact-checker from 6.6" in by_key["sales_tax"].note
    # The user's own number isn't the fact-checker's to judge.
    assert by_key["annual_miles"].confidence == "user"
    assert [a.key for a in applied] == ["purchase_price", "sales_tax"]


def test_correction_without_a_real_source_is_ignored() -> None:
    spec, _ = built()
    check = FactCheck.model_validate(
        {
            "checks": [
                {
                    "key": "purchase_price",
                    "verdict": "uncertain",
                    "reason": "Hmm.",
                    "corrected_value": 1.0,
                    "corrected_source_ids": [55],
                }
            ]
        }
    ).checks
    apply_checks(spec, check, SOURCES)
    price = next(v for v in spec.variables if v.key == "purchase_price")
    assert (price.value, price.confidence) == (42_000, "uncertain")


async def test_decide_flow_end_to_end(store: RunStore) -> None:
    run = store.create("Lease or buy an EV in Georgia?")
    settings = Settings(anthropic_api_key="")
    provider = FakeProvider(intake={**INTAKE_WITH_QUESTIONS, "questions": []})
    await execute_run(run, provider=provider, models=MODELS, settings=settings)

    types = [e.type for e in run.events]
    assert types[-1] == "run.finished"
    assert (
        types.index("plan.ready")
        < types.index("facts.checked")
        < types.index("decision.ready")
        < types.index("answer.ready")
    )
    decision = next(e for e in run.events if e.type == "decision.ready").data
    ev = decision["analysis"]["evaluation"]
    assert [o["name"] for o in ev["options"]] == ["Lease", "Buy"]
    advocate = next(e for e in run.events if e.type == "advocate.ready").data
    # The devil's advocate argues for whichever option lost, with only real sources.
    assert advocate["case_for"] == ev["options"][1 - ev["winner"]]["name"]
    assert advocate["advocacy"]["points"][0]["source_ids"] == [1]
    # The writer saw the engine's result, so its headline can agree with it.
    writer_prompt = next(c for c in provider.structured_calls if c["output"] == "WrittenAnswer")
    assert "Decision model result (computed by code)" in writer_prompt["prompt"]


async def test_understand_mode_skips_the_decision_model(store: RunStore) -> None:
    run = store.create("How does the Fed set rates?")
    provider = FakeProvider(intake={**INTAKE_WITH_QUESTIONS, "mode": "understand", "questions": []})
    await execute_run(
        run, provider=provider, models=MODELS, settings=Settings(anthropic_api_key="")
    )
    assert "decision.ready" not in [e.type for e in run.events]
    assert {c["output"] for c in provider.structured_calls} == {
        "IntakeResult",
        "Plan",
        "WrittenAnswer",
    }


async def test_failed_devils_advocate_does_not_sink_the_run(store: RunStore) -> None:
    class BrokenAdvocate(FakeProvider):
        async def structured(self, **kwargs):  # type: ignore[override]
            if kwargs["output"].__name__ == "Advocacy":
                raise RuntimeError("advocate down")
            return await super().structured(**kwargs)

    run = store.create("Lease or buy?")
    provider = BrokenAdvocate(intake={**INTAKE_WITH_QUESTIONS, "questions": []})
    await execute_run(
        run, provider=provider, models=MODELS, settings=Settings(anthropic_api_key="")
    )
    assert run.events[-1].type == "run.finished"
    assert any(e.type == "agent.failed" and e.agent == "devils-advocate" for e in run.events)


async def test_recompute_endpoint_runs_the_engine(client: httpx.AsyncClient) -> None:
    spec, _ = built()
    first = (await client.post("/recompute", json=spec.model_dump())).json()
    for v in spec.variables:
        if v.key == "monthly_lease_payment":
            v.value = 150
    second = (await client.post("/recompute", json=spec.model_dump())).json()
    lease_total = [r["evaluation"]["options"][0]["total"] for r in (first, second)]
    assert lease_total[1] < lease_total[0]
    assert set(first) == {"evaluation", "tipping_points", "sensitivity"}


async def test_recompute_rejects_unknown_template_and_missing_inputs(
    client: httpx.AsyncClient,
) -> None:
    spec, _ = built()
    bad = spec.model_dump() | {"template": "crystal_ball"}
    assert (await client.post("/recompute", json=bad)).status_code == 422
    partial = spec.model_dump()
    partial["variables"] = partial["variables"][:3]
    response = await client.post("/recompute", json=partial)
    assert response.status_code == 422
    assert "Missing inputs" in response.json()["detail"]


async def test_run_events_for_decide_are_valid_types() -> None:
    # Guard: the new event names are part of the typed event list.
    run = Run("q")
    for name in ("decision.ready", "facts.checked", "advocate.ready"):
        await run.emit(name)  # type: ignore[arg-type]
    assert len(run.events) == 3
