"""Runs the research team, step by step, in plain Python (see ADR 0001 and 0003).

    intake -> (user answers) -> planner -> researchers in parallel -> writer

The model decides what to search and what to write. This code decides the order,
the parallelism, the budget checks and what happens on failure.
"""

import asyncio
import logging

from app.agents.intake import IntakeResult, run_intake
from app.agents.planner import run_planner
from app.agents.researcher import run_researcher
from app.agents.writer import run_writer
from app.config import ModelsConfig, Settings
from app.providers.base import Provider, ResearchResult
from app.runs import Run

logger = logging.getLogger("decision_agent")


def build_context(question: str, intake: IntakeResult, answers: dict[str, str] | None) -> str:
    """Everything later agents need to know about the user's request."""
    lines = [
        f"# User question\n{question}",
        f"Restated: {intake.restated_question}",
        f"Mode: {intake.mode}",
    ]
    if intake.sensitive:
        lines.append(f"Sensitive topic: yes ({intake.sensitive_reason}). Inform, don't decide.")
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
    run: Run, *, provider: Provider, models: ModelsConfig, settings: Settings
) -> None:
    await run.emit("run.started", question=run.question)
    try:
        intake = await run_intake(run, provider=provider, models=models)
        await run.emit("intake.questions", **intake.model_dump())

        answers: dict[str, str] | None = None
        if intake.questions:
            answers = await run.wait_for_answers(settings.answer_timeout_s)
            await run.emit("intake.answered", answers=answers or {}, skipped=not answers)

        context = build_context(run.question, intake, answers)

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

        run.check_budget()
        await run_writer(run, context=context, findings=findings, provider=provider, models=models)
        await run.emit("run.finished", total_cost_usd=run.total_cost_usd)
    except Exception as exc:
        logger.exception("Run %s failed", run.id)
        await run.emit("run.failed", error=f"{type(exc).__name__}: {exc}")
