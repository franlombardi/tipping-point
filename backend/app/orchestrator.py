"""Runs the research team, step by step, in plain Python (see ADR 0001 and 0003).

    profile memory -> intake -> (user answers, saved to memory) -> planner
    -> researchers in parallel -> ...
        understand mode:            writer
        decide, health or legal:    writer in "inform, don't decide" mode
        decide or track mode:       modeler -> fact-checker -> decision engine (code)
                                    -> devil's advocate and writer in parallel
        track mode:                 ...then the decision is saved as a watch (app/tracking.py)

The model decides what to search and what to write. This code decides the order,
the parallelism, the budget checks and what happens on failure.
"""

import asyncio
import json
import logging
from datetime import UTC, datetime

from app.agents.devils_advocate import run_devils_advocate
from app.agents.fact_checker import run_fact_checker
from app.agents.intake import IntakeResult, run_intake
from app.agents.modeler import run_modeler
from app.agents.planner import run_planner
from app.agents.researcher import run_researcher
from app.agents.writer import SourceRef, build_notes, run_writer
from app.config import ModelsConfig, Settings
from app.db import Database, ProfileFact
from app.engine.analysis import analyze
from app.engine.spec import DecisionSpec
from app.engine.summary import describe
from app.providers.base import Provider, ResearchResult
from app.runs import Run
from app.tracking import NotWatchable, new_watch

logger = logging.getLogger("tipping_point")


# Sensitive kinds where no decision model is built: the answer informs, it never picks.
INFORM_ONLY_KINDS = frozenset({"health", "legal"})


def inform_only(intake: IntakeResult) -> bool:
    return intake.sensitive_kind in INFORM_ONLY_KINDS


def build_context(
    question: str,
    intake: IntakeResult,
    answers: dict[str, str] | None,
    remembered: list[ProfileFact] | None = None,
) -> str:
    """Everything later agents need to know about the user's request."""
    lines = [
        f"# User question\n{question}",
        f"Restated: {intake.restated_question}",
        f"Mode: {intake.mode}",
    ]
    if intake.sensitive:
        lines.append(f"Sensitive topic: yes ({intake.sensitive_reason}). Inform, don't decide.")
    if remembered:
        lines.append(
            "# What the user told us in earlier runs\n"
            + "\n".join(f"- {f.question} -> {f.answer}" for f in remembered)
        )
    qa = [
        f"- {q.question} -> {answers[q.id].strip()}"
        for q in intake.questions
        if answers and answers.get(q.id, "").strip()
    ]
    if qa:
        lines.append("# What the user told us\n" + "\n".join(qa))
    elif intake.questions:
        lines.append(
            "# What the user told us\n(The user skipped the questions. State assumptions.)"
        )
    return "\n".join(lines)


async def execute_run(
    run: Run,
    *,
    provider: Provider,
    models: ModelsConfig,
    settings: Settings,
    setup: dict[str, str] | None = None,
    memory: Database | None = None,
) -> None:
    await run.emit("run.started", question=run.question, **(setup or {}))
    try:
        known = memory.list_facts() if memory else []
        intake = await run_intake(run, provider=provider, models=models, known=known)
        await run.emit("intake.questions", **intake.model_dump())
        remembered = [f for f in known if f.key in intake.used_facts]
        if remembered:
            await run.emit(
                "memory.used",
                facts=[f.model_dump(mode="json") for f in remembered],
            )

        answers: dict[str, str] | None = None
        if intake.questions:
            answers = await run.wait_for_answers(settings.answer_timeout_s)
            await run.emit("intake.answered", answers=answers or {}, skipped=not answers)
            # Health and legal answers are not remembered: private by default (ADR 0006).
            # "Don't remember" (remember=False) keeps them for this run only.
            if memory and answers and run.remember_answers and not inform_only(intake):
                remember_answers(memory, run.id, intake, answers)

        context = build_context(run.question, intake, answers, remembered)

        run.check_budget()
        plan = await run_planner(
            run,
            context=context,
            max_researchers=settings.max_researchers,
            provider=provider,
            models=models,
        )

        run.check_budget()
        results = await asyncio.gather(
            *(
                run_researcher(
                    run,
                    agent=f"researcher-{sub.id[1:]}",
                    sub_question=sub.question,
                    context=context,
                    teammates=[s.question for s in plan.sub_questions if s is not sub],
                    provider=provider,
                    models=models,
                    max_searches=settings.research_max_searches,
                )
                for sub in plan.sub_questions
            ),
            return_exceptions=True,
        )
        findings: list[tuple[str, ResearchResult]] = []
        for sub, result in zip(plan.sub_questions, results, strict=True):
            if isinstance(result, BaseException):
                logger.warning("Researcher %s failed: %s", sub.id, result)
                await run.emit(
                    "agent.failed",
                    f"researcher-{sub.id[1:]}",
                    error=f"{type(result).__name__}: {result}",
                )
            else:
                findings.append((sub.question, result))
        if not findings:
            raise RuntimeError("Every researcher failed")

        notes, sources = build_notes(findings)
        run.check_budget()
        # Keep track questions build the same decision model, then save it as a watch.
        if intake.mode in ("decide", "track") and not inform_only(intake):
            spec = await decide(
                run,
                context=context,
                notes=notes,
                sources=sources,
                provider=provider,
                models=models,
                sensitive=intake.sensitive,
                track=intake.mode == "track",
            )
            if intake.mode == "track" and memory is not None:
                await start_watching(run, memory, spec, sources, setup or {})
        else:
            await run_writer(
                run,
                context=context,
                notes=notes,
                sources=sources,
                provider=provider,
                models=models,
                inform_only=intake.sensitive,
            )
        await run.emit("run.finished", total_cost_usd=run.total_cost_usd)
    except Exception as exc:
        logger.exception("Run %s failed", run.id)
        await run.emit("run.failed", error=f"{type(exc).__name__}: {exc}")


def remember_answers(
    memory: Database, run_id: str, intake: IntakeResult, answers: dict[str, str]
) -> None:
    """Save each answered question as a profile fact. Plain code, no model call."""
    now = datetime.now(UTC)
    for q in intake.questions:
        answer = answers.get(q.id, "").strip()
        if answer:
            memory.save_fact(key=q.id, question=q.question, answer=answer, run_id=run_id, now=now)


async def decide(
    run: Run,
    *,
    context: str,
    notes: str,
    sources: list[SourceRef],
    provider: Provider,
    models: ModelsConfig,
    sensitive: bool = False,
    track: bool = False,
) -> DecisionSpec:
    """Build the decision model, check its numbers, compute it, then argue and explain."""
    spec = await run_modeler(
        run,
        context=context,
        notes=notes,
        sources=sources,
        provider=provider,
        models=models,
        track=track,
    )
    run.check_budget()
    await run_fact_checker(run, spec=spec, sources=sources, provider=provider, models=models)

    # The decision engine is plain code; it appears on the map like an agent, at zero cost.
    await run.emit("agent.started", "engine", task="Compute the result", tier=None)
    analysis = analyze(spec)
    await run.emit(
        "decision.ready",
        "engine",
        spec=spec.model_dump(),
        analysis=analysis.model_dump(),
        sources=[s.model_dump() for s in sources],
    )
    ev = analysis.evaluation
    await run.emit(
        "agent.finished",
        "engine",
        winner=ev.options[ev.winner].name if ev.winner >= 0 else None,
        margin=ev.margin,
        tipping_points=len(analysis.tipping_points),
    )

    run.check_budget()
    summary = describe(spec, analysis)
    loser = spec.options[1] if ev.winner == 0 else spec.options[0]
    advocate, writer = await asyncio.gather(
        run_devils_advocate(
            run,
            context=context,
            notes=notes,
            decision=summary,
            case_for=loser,
            sources=sources,
            provider=provider,
            models=models,
        ),
        run_writer(
            run,
            context=context,
            notes=notes,
            sources=sources,
            provider=provider,
            models=models,
            decision=summary,
            inform_only=sensitive,
        ),
        return_exceptions=True,
    )
    # The devil's advocate is a bonus; only the writer is required.
    if isinstance(advocate, BaseException):
        logger.warning("Devil's advocate failed: %s", advocate)
        await run.emit(
            "agent.failed", "devils-advocate", error=f"{type(advocate).__name__}: {advocate}"
        )
    if isinstance(writer, BaseException):
        raise writer
    return spec


async def start_watching(
    run: Run, db: Database, spec: DecisionSpec, sources: list[SourceRef], setup: dict[str, str]
) -> None:
    """Save the decision as a watch. If nothing in it can be re-checked, say so and go on."""
    try:
        watch = db.add_watch(
            new_watch(
                run_id=run.id,
                question=run.question,
                spec=spec,
                sources=sources,
                setup=setup,
                now=datetime.now(UTC),
            )
        )
    except NotWatchable as exc:
        await run.emit("watch.created", watch_id=None, reason=str(exc))
        return
    await run.emit(
        "watch.created",
        watch_id=watch.id,
        every_days=watch.every_days,
        next_check_at=watch.next_check_at.isoformat(),
        keys=json.loads(watch.keys),
    )
