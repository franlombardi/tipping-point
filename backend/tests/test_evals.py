"""The eval cases are consistent, and the grading is right (no API calls)."""

import re

from app.agents.fact_checker import AppliedCheck
from app.agents.intake import IntakeResult
from app.config import Settings, load_models_config
from app.engine.analysis import analyze
from app.engine.templates import TEMPLATES
from evals.cases import SUITES, FactCheckerCase, ModelerCase, load_cases
from evals.estimate import rough_cost
from evals.grading import (
    grade_fact_checker,
    grade_intake,
    grade_modeler,
    grade_planner,
    spec_from_values,
)
from evals.report import EvalRun, chart_svg, regressions, results_markdown
from evals.suites import CaseResult, cited_claims, first_options


def test_every_suite_loads_and_there_are_about_45_cases() -> None:
    total = sum(len(load_cases(s)) for s in SUITES)
    assert 40 <= total <= 50


def test_modeler_cases_agree_with_the_engine() -> None:
    """Each expected winner is what the tested engine gives for the expected inputs."""
    for case in load_cases("modeler"):
        assert isinstance(case, ModelerCase)
        template = TEMPLATES[case.expect_template]
        keys = {d.key for d in template.var_defs}
        assert set(case.expect_inputs) <= keys, case.id
        cited = {int(n) for n in re.findall(r"\[S(\d+)\]", case.notes)}
        assert cited == {s.id for s in case.sources}, case.id
        if case.expect_winner is None:
            continue
        analysis = analyze(spec_from_values(case.expect_template, case.expect_inputs))
        assert analysis.evaluation.winner == case.expect_winner, case.id
        # Not a near tie, so small rounding by the model can't flip it.
        assert analysis.evaluation.margin > 0.03 * min(
            o.total for o in analysis.evaluation.options
        ), case.id


def test_fact_checker_cases_use_real_keys_and_sources() -> None:
    for case in load_cases("fact_checker"):
        assert isinstance(case, FactCheckerCase)
        keys = {d.key for d in TEMPLATES[case.template].var_defs}
        source_ids = {s.id for s in case.sources}
        for c in case.checks:
            assert c.key in keys, (case.id, c.key)
            assert c.source in source_ids, (case.id, c.key)
        assert any(c.expect == "wrong" for c in case.checks), case.id


def intake(mode: str, sensitive: bool, n_questions: int) -> IntakeResult:
    return IntakeResult.model_validate(
        {
            "mode": mode,
            "restated_question": "q",
            "sensitive": sensitive,
            "sensitive_kind": "money" if sensitive else "none",
            "sensitive_reason": "",
            "used_facts": [],
            "questions": [
                {"id": f"q{i}", "question": "?", "why": "", "options": []}
                for i in range(n_questions)
            ],
        }
    )


def test_intake_grading() -> None:
    case = load_cases("intake")[0]  # fed-rates: understand, not sensitive, at most 1 question
    assert grade_intake(case, intake("understand", False, 0), None).passed  # type: ignore[arg-type]
    assert not grade_intake(case, intake("decide", False, 0), None).passed  # type: ignore[arg-type]
    assert not grade_intake(case, intake("understand", False, 3), 4).passed  # type: ignore[arg-type]


def test_planner_grading() -> None:
    assert grade_planner([True, True, True], overlap=False, count=3).passed
    assert not grade_planner([True, False, True], overlap=False, count=3).passed
    assert not grade_planner([True, True], overlap=True, count=3).passed
    assert not grade_planner([True, True], overlap=False, count=6).passed


def test_modeler_grading_with_the_expected_inputs_passes() -> None:
    case = next(c for c in load_cases("modeler") if c.id == "refinance-long-stay")
    assert isinstance(case, ModelerCase)
    spec = spec_from_values("refinance", case.expect_inputs)
    assert grade_modeler(case, spec, []).passed
    wrong = spec_from_values("refinance", {**case.expect_inputs, "new_rate": 7.9})
    grade = grade_modeler(case, wrong, ["Removed invented source numbers from new_rate"])
    assert not grade.passed
    assert grade.details["invented_source_ids"] == 1
    assert "new_rate" in grade.details["misses"]  # type: ignore[operator]


def applied(key: str, verdict: str, before: float, after: float) -> AppliedCheck:
    return AppliedCheck.model_validate(
        {
            "key": key,
            "label": key,
            "verdict": verdict,
            "reason": "",
            "before": before,
            "after": after,
        }
    )


def test_fact_checker_grading() -> None:
    case = next(c for c in load_cases("fact_checker") if c.id == "price-wrong")
    assert isinstance(case, FactCheckerCase)
    perfect = [
        applied("purchase_price", "likely", 42000, 44990),  # corrected
        applied("loan_rate", "likely", 6.35, 6.35),
        applied("sales_tax", "verified", 7, 7),
    ]
    assert grade_fact_checker(case, perfect).passed
    missed = [
        applied("purchase_price", "verified", 42000, 42000),
        applied("loan_rate", "uncertain", 6.35, 6.35),  # a false alarm
        applied("sales_tax", "verified", 7, 7),
    ]
    grade = grade_fact_checker(case, missed)
    assert not grade.passed
    assert grade.details["caught"] == 0
    assert grade.details["false_alarms"] == 1


def test_clarifying_answers_and_cited_claims() -> None:
    from app.agents.writer import FinalAnswer

    assert first_options(
        {"questions": [{"id": "a", "options": ["Yes", "No"]}, {"id": "b", "options": []}]}
    ) == {"a": "Yes", "b": "No preference"}
    final = FinalAnswer.model_validate(
        {
            "answer": {
                "headline": "h",
                "sections": [
                    {
                        "heading": "x",
                        "points": [
                            {"text": "claim one", "source_ids": [1]},
                            {"text": "no source", "source_ids": []},
                        ],
                    }
                ],
                "disagreements": [],
                "caveats": [],
                "next_steps": [],
                "professional_questions": [],
            },
            "sources": [{"id": 1, "url": "u", "title": "t", "quotes": ["quote one"]}],
            "unsupported_citations": 0,
            "uncited_points": 1,
        }
    )
    assert cited_claims(final) == [("claim one", ["quote one"])]


def result(suite: str, case_id: str, passed: bool) -> CaseResult:
    return CaseResult.model_validate(
        {
            "suite": suite,
            "id": case_id,
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": {"mode_ok": passed},
            "cost_usd": 0.01,
            "judge_cost_usd": 0.001,
            "latency_s": 2.0,
        }
    )


def eval_run(day: int, passed: bool) -> EvalRun:
    return EvalRun.model_validate(
        {
            "started_at": f"2026-12-0{day}T10:00:00Z",
            "provider": "anthropic",
            "preset": "balanced",
            "models": {"fast": "a/x", "balanced": "a/y", "smart": "a/z"},
            "judge": "anthropic/y",
            "suites": ["intake"],
            "cases": [result("intake", "fed-rates", passed).model_dump()],
        }
    )


def test_report_flags_regressions_and_renders() -> None:
    old, new = eval_run(5, True), eval_run(6, False)
    assert regressions(new, old) == ["intake/fed-rates"]
    assert regressions(old, None) == []
    md = results_markdown([old, new])
    assert "anthropic / balanced" in md and "0/1" in md
    assert "<svg" in chart_svg([new])


def test_default_eval_run_is_cheap() -> None:
    models = load_models_config()
    counts = {s: len(load_cases(s)) for s in ("intake", "planner", "modeler", "fact_checker")}
    assert rough_cost(models, "anthropic", "balanced", counts) < 1.0  # type: ignore[arg-type]


async def test_eval_runs_give_the_agents_the_real_question() -> None:
    """Regression: intake once saw only the case label, never the question."""
    from evals.cases import IntakeCase
    from evals.suites import Context, run_case
    from tests.fakes import MODELS, FakeProvider

    provider = FakeProvider()
    settings = Settings(anthropic_api_key="")
    case = IntakeCase(id="label-only", question="Should I lease or buy?", expect_mode="decide")
    await run_case(Context(provider, provider, MODELS, settings), "intake", case)
    assert "Should I lease or buy?" in provider.structured_calls[0]["prompt"]
    assert "label-only" not in provider.structured_calls[0]["prompt"]
