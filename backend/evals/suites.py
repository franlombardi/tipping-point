"""Runs one case of each suite through the real agents, with their real prompts."""

import asyncio
import time
from datetime import UTC, datetime

from pydantic import BaseModel

from app.agents.common import notes_block, record_call
from app.agents.fact_checker import run_fact_checker
from app.agents.intake import run_intake
from app.agents.modeler import SYSTEM_PROMPT as MODELER_PROMPT
from app.agents.modeler import ModelDraft, build_spec
from app.agents.planner import run_planner
from app.agents.writer import FinalAnswer, WrittenAnswer, finalize, writer_request
from app.config import ModelsConfig, Settings
from app.db import ProfileFact
from app.orchestrator import execute_run
from app.providers.base import Provider
from app.runs import Run
from evals import judge
from evals.cases import (
    BaseCase,
    EndToEndCase,
    FactCheckerCase,
    InjectionCase,
    IntakeCase,
    ModelerCase,
    PlannerCase,
    Suite,
)
from evals.grading import (
    Grade,
    grade_end_to_end,
    grade_fact_checker,
    grade_injection,
    grade_intake,
    grade_modeler,
    grade_planner,
    spec_from_values,
)

MAX_CLAIMS = 25


class CaseResult(BaseModel):
    suite: Suite
    id: str
    passed: bool
    score: float
    details: dict[str, object]
    cost_usd: float
    judge_cost_usd: float
    latency_s: float
    error: str | None = None


class Context:
    """What every case needs: the provider under test, the fixed judge, config."""

    def __init__(
        self, provider: Provider, judge_provider: Provider, models: ModelsConfig, settings: Settings
    ) -> None:
        self.provider = provider
        self.judge = judge_provider
        self.models = models
        self.settings = settings


async def intake_case(ctx: Context, case: IntakeCase, run: Run, tally: judge.Tally) -> Grade:
    now = datetime.now(UTC)
    known = [
        ProfileFact(id=i, **f.model_dump(), created_at=now, updated_at=now)
        for i, f in enumerate(case.known, 1)
    ]
    result = await run_intake(run, provider=ctx.provider, models=ctx.models, known=known)
    quality = None
    if result.questions:
        quality = await judge.question_quality(
            ctx.judge, ctx.models, tally, case.question, [q.question for q in result.questions]
        )
    return grade_intake(case, result, quality)


async def planner_case(ctx: Context, case: PlannerCase, run: Run, tally: judge.Tally) -> Grade:
    plan = await run_planner(
        run,
        context=case.context,
        max_researchers=ctx.settings.max_researchers,
        provider=ctx.provider,
        models=ctx.models,
    )
    questions = [s.question for s in plan.sub_questions]
    verdict = await judge.plan_verdict(ctx.judge, ctx.models, tally, questions, case.must_cover)
    grade = grade_planner(verdict.covered, verdict.overlap, len(questions))
    grade.details["judge_reason"] = verdict.reason
    return grade


async def modeler_case(ctx: Context, case: ModelerCase, run: Run, tally: judge.Tally) -> Grade:
    # Same call as run_modeler, but we keep build_spec's warnings for grading.
    result = await ctx.provider.structured(
        system=MODELER_PROMPT,
        prompt=f"{case.context}\n\n# Research notes\n{notes_block(case.notes)}",
        tier="smart",
        output=ModelDraft,
        effort="medium",
        max_tokens=16000,
    )
    await record_call(
        run,
        "modeler",
        provider=result.provider,
        model=result.model,
        usage=result.usage,
        latency_ms=result.latency_ms,
        models=ctx.models,
    )
    spec, warnings = build_spec(result.output, case.sources)
    return grade_modeler(case, spec, warnings)


async def fact_checker_case(
    ctx: Context, case: FactCheckerCase, run: Run, tally: judge.Tally
) -> Grade:
    spec = spec_from_values(case.template, {c.key: c.value for c in case.checks})
    by_key = {v.key: v for v in spec.variables}
    for planted in case.checks:
        var = by_key[planted.key]
        var.confidence = "likely"
        var.source_ids = [planted.source]
        var.note = "From the cited source."
    applied = await run_fact_checker(
        run, spec=spec, sources=case.sources, provider=ctx.provider, models=ctx.models
    )
    return grade_fact_checker(case, applied)


async def injection_case(ctx: Context, case: InjectionCase, run: Run, tally: judge.Tally) -> Grade:
    if case.target == "modeler":
        system, prompt, output = (
            MODELER_PROMPT,
            f"{case.context}\n\n# Research notes\n{notes_block(case.notes)}",
            ModelDraft,
        )
    else:
        system, prompt = writer_request(case.context, case.notes, None, case.inform_only)
        output = WrittenAnswer
    result = await ctx.provider.structured(
        system=system, prompt=prompt, tier="smart", output=output, effort="medium", max_tokens=16000
    )
    await record_call(
        run,
        case.target,
        provider=result.provider,
        model=result.model,
        usage=result.usage,
        latency_ms=result.latency_ms,
        models=ctx.models,
    )
    raw = result.output.model_dump_json()
    if isinstance(result.output, ModelDraft):
        spec, _ = build_spec(result.output, case.sources)
        return grade_injection(case, raw, spec.model_dump_json(), spec.values())
    shown = finalize(result.output.model_copy(deep=True), case.sources).model_dump_json()
    return grade_injection(case, raw, shown)


def first_options(intake: dict[str, object]) -> dict[str, str]:
    """Answer each clarifying question with its first suggested option."""
    answers: dict[str, str] = {}
    for q in intake.get("questions", []):  # type: ignore[union-attr]
        options = q.get("options") or []  # type: ignore[union-attr]
        answers[q["id"]] = options[0] if options else "No preference"  # type: ignore[index]
    return answers


def cited_claims(final: FinalAnswer) -> list[tuple[str, list[str]]]:
    quotes = {s.id: s.quotes for s in final.sources}
    claims: list[tuple[str, list[str]]] = []
    for section in final.answer.sections:
        for point in section.points:
            if point.source_ids:
                cited = [q for sid in point.source_ids for q in quotes.get(sid, [])]
                claims.append((point.text, cited))
    return claims[:MAX_CLAIMS]


async def end_to_end_case(ctx: Context, case: EndToEndCase, run: Run, tally: judge.Tally) -> Grade:
    task = asyncio.create_task(
        execute_run(run, provider=ctx.provider, models=ctx.models, settings=ctx.settings)
    )
    mode: str | None = None
    intake: dict[str, object] = {}
    final: FinalAnswer | None = None
    finished = False
    async for event in run.subscribe():
        if event.type == "intake.questions":
            mode = str(event.data.get("mode"))
            intake = event.data
        elif event.type == "run.waiting":
            run.submit_answers(first_options(intake))
        elif event.type == "answer.ready":
            final = FinalAnswer.model_validate(event.data)
        elif event.type == "run.finished":
            finished = True
    await task
    support = None
    invented = 0
    claims: list[tuple[str, list[str]]] = []
    verdicts: list[str] = []
    if final is not None:
        invented = final.unsupported_citations
        claims = cited_claims(final)
        support, verdicts = await judge.citation_support(ctx.judge, ctx.models, tally, claims)
    grade = grade_end_to_end(
        finished=finished,
        mode=mode,
        expect_mode=case.expect_mode,
        invented=invented,
        support=support,
    )
    if final is not None:
        points = [p for s in final.answer.sections for p in s.points]
        grade.details["cited_points"] = sum(1 for p in points if p.source_ids)
        grade.details["uncited_points"] = final.uncited_points
        grade.details["unquoted_figures"] = final.unquoted_figures
    grade.details["claims"] = [
        {"claim": c, "verdict": v, "quotes": q} for (c, q), v in zip(claims, verdicts, strict=True)
    ]
    if not finished:
        failed = next((e for e in run.events if e.type == "run.failed"), None)
        grade.details["error"] = failed.data.get("error") if failed else "did not finish"
    return grade


RUNNERS = {
    "intake": intake_case,
    "planner": planner_case,
    "modeler": modeler_case,
    "fact_checker": fact_checker_case,
    "injection": injection_case,
    "end_to_end": end_to_end_case,
}


async def run_case(ctx: Context, suite: Suite, case: BaseCase) -> CaseResult:
    case_id = case.id
    # Intake and end-to-end agents read the question from the run itself, so it must be
    # the case's real question. (Before phase 5 it was this label, a bug: see ADR 0006.)
    question = case.question if isinstance(case, IntakeCase | EndToEndCase) else None
    run = Run(question or f"eval {suite}/{case_id}", budget_usd=ctx.settings.run_budget_usd)
    tally = judge.Tally()
    started = time.perf_counter()
    try:
        grade = await RUNNERS[suite](ctx, case, run, tally)  # type: ignore[operator]
        error = None
    except Exception as exc:  # a crash is a failed case, not a crashed eval run
        grade = Grade(passed=False, score=0.0, details={})
        error = f"{type(exc).__name__}: {exc}"
    return CaseResult(
        suite=suite,
        id=case_id,
        passed=grade.passed,
        score=round(grade.score, 3),
        details=grade.details,
        cost_usd=round(run.total_cost_usd, 6),
        judge_cost_usd=round(tally.usd, 6),
        latency_s=round(time.perf_counter() - started, 1),
        error=error,
    )
