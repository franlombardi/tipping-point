"""Keep track: saved decisions that are re-checked and raise an alert when the answer changes.

A re-check is a small run, shown on the thinking map like any other:

    researchers (one per watched input, in parallel) -> updater -> fact-checker
    -> decision engine (code) -> compare with the saved answer (code) -> alert or not

Only the inputs that matter most are re-researched (at most 3), so a re-check costs a
few cents. Whether to alert is decided by code, never by a model (see ADR 0007).
"""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel

from app.agents.fact_checker import run_fact_checker
from app.agents.researcher import run_researcher
from app.agents.updater import run_updater
from app.agents.writer import SourceRef, build_notes
from app.config import ModelsConfig, Settings
from app.db import CheckRow, Database, WatchRow
from app.engine.analysis import analyze
from app.engine.spec import Analysis, DecisionSpec, Evaluation, Unit
from app.engine.summary import fmt
from app.engine.templates import TEMPLATES
from app.providers.base import Provider, ResearchResult
from app.runs import Run

logger = logging.getLogger("decision_agent")

# Inputs worth re-researching: ones that came from research, not from you or a default.
RESEARCHED = frozenset({"verified", "likely", "uncertain"})
MAX_WATCHED = 3
SCHEDULES = (1, 7, 30)  # days between re-checks: daily, weekly, monthly


class NotWatchable(ValueError):
    """This decision has nothing a re-check could update."""


class Change(BaseModel):
    key: str
    label: str
    unit: Unit
    before: float
    after: float


class Outcome(BaseModel):
    changes: list[Change]
    unconfirmed: list[str]  # labels of inputs a source changed but the fact-checker doubted
    not_found: list[str] = []  # labels of watched inputs with no current, sourced figure
    old_winner: str | None
    new_winner: str | None
    old_margin: float
    new_margin: float
    flipped: bool
    alert: bool
    message: str


def is_money(spec: DecisionSpec) -> bool:
    return TEMPLATES[spec.template].key != "weighted"


def winner_name(spec: DecisionSpec, ev: Evaluation) -> str | None:
    return spec.options[ev.winner] if ev.winner >= 0 else None


def choose_keys(spec: DecisionSpec, analysis: Analysis) -> list[str]:
    """The inputs worth re-checking that move the answer most (by the engine's sensitivity).

    Worth re-checking: anything research backed with a source, plus the figures the template
    marks as set by the market (a refinance rate), even if research gave no source. Never
    what you told us, and never unsourced guesses about your plans (how long you'll keep it).
    """
    template = TEMPLATES.get(spec.template)
    market = template.market if template else frozenset()
    researched = {
        v.key
        for v in spec.variables
        if v.confidence != "user"
        and ((v.confidence in RESEARCHED and v.source_ids) or v.key in market)
    }
    by_swing = [s.key for s in analysis.sensitivity if s.key in researched]
    rest = [v.key for v in spec.variables if v.key in researched and v.key not in by_swing]
    return (by_swing + rest)[:MAX_WATCHED]


def default_threshold(margin: float, money: bool) -> float:
    """Alert when the gap moves by a fifth of itself, and at least $250 (or 5 points)."""
    if money:
        return float(max(250, round(abs(margin) * 0.2 / 50) * 50))
    return float(max(5, round(abs(margin) * 0.2)))


def _gap(value: float, money: bool) -> str:
    return fmt(value, "usd") if money else f"{value:g} points"


def compare(
    old_spec: DecisionSpec,
    new_spec: DecisionSpec,
    *,
    old_winner: str | None,
    old_margin: float,
    new_eval: Evaluation,
    threshold: float,
    unconfirmed: list[str] | None = None,
    not_found: list[str] | None = None,
) -> Outcome:
    """Plain code: what changed, did the answer flip, and is it worth an alert?"""
    money = is_money(new_spec)
    before = {v.key: v for v in old_spec.variables}
    changes = [
        Change(key=v.key, label=v.label, unit=v.unit, before=before[v.key].value, after=v.value)
        for v in new_spec.variables
        if v.key in before and abs(v.value - before[v.key].value) > 1e-9
    ]
    new_winner = winner_name(new_spec, new_eval)
    new_margin = new_eval.margin
    flipped = new_winner != old_winner
    alert = flipped or abs(new_margin - old_margin) >= threshold

    what = "; ".join(f"{c.label} {fmt(c.before, c.unit)} → {fmt(c.after, c.unit)}" for c in changes)
    if flipped:
        now = f"{new_winner} now wins by {_gap(new_margin, money)}" if new_winner else "it's a tie"
        was = f"{old_winner} by {_gap(old_margin, money)}" if old_winner else "a tie"
        message = f"The answer changed: {now} (was {was})."
    elif alert:
        message = (
            f"{new_winner} still wins, but the gap moved from {_gap(old_margin, money)} "
            f"to {_gap(new_margin, money)}."
        )
    elif changes:
        message = (
            f"Some figures moved, but the answer holds: {new_winner} still wins by "
            f"{_gap(new_margin, money)}."
        )
    elif not_found or unconfirmed:
        # Nothing confirmed is not the same as nothing changed: say which one it is.
        message = (
            f"No confirmed new figures, so the saved answer stands: {new_winner} wins by "
            f"{_gap(new_margin, money)}."
        )
    else:
        message = "No change: today's sources give the same figures and the same answer."
    if what:
        message += f" What moved: {what}."
    if unconfirmed:
        message += f" Not applied (couldn't confirm): {', '.join(unconfirmed)}."
    if not_found:
        message += f" No current, sourced figure found for: {', '.join(not_found)}."
    return Outcome(
        changes=changes,
        unconfirmed=unconfirmed or [],
        not_found=not_found or [],
        old_winner=old_winner,
        new_winner=new_winner,
        old_margin=old_margin,
        new_margin=new_margin,
        flipped=flipped,
        alert=alert,
        message=message,
    )


def new_watch(
    *,
    run_id: str,
    question: str,
    spec: DecisionSpec,
    sources: list[SourceRef],
    setup: dict[str, str],
    now: datetime,
    every_days: int = 7,
) -> WatchRow:
    """A watch for a decision, or NotWatchable if no researched input could be re-checked."""
    analysis = analyze(spec)
    keys = choose_keys(spec, analysis)
    if not keys:
        raise NotWatchable(
            "Nothing here can be re-checked: no number has a source or is set by the market."
        )
    ev = analysis.evaluation
    money = is_money(spec)
    return WatchRow(
        run_id=run_id,
        question=question,
        title=spec.title,
        spec=spec.model_dump_json(),
        sources=json.dumps([s.model_dump() for s in _referenced(sources, spec)]),
        keys=json.dumps(keys),
        winner=winner_name(spec, ev),
        margin=ev.margin,
        money=money,
        threshold=default_threshold(ev.margin, money),
        every_days=every_days,
        provider=setup.get("provider", ""),
        preset=setup.get("preset", ""),
        created_at=now,
        next_check_at=now + timedelta(days=every_days),
    )


def _referenced(sources: list[SourceRef], spec: DecisionSpec) -> list[SourceRef]:
    used = {sid for v in spec.variables for sid in v.source_ids}
    return [s for s in sources if s.id in used]


def recheck_question(watch: WatchRow) -> str:
    return f"Re-check: {watch.title}"


def _sub_questions(spec: DecisionSpec, keys: list[str], since: datetime) -> list[str]:
    """One research question per watched input, with enough context to find the same figure.

    Without the decision and its options a researcher can't tell which product, trim or
    loan the number is about (a live test found the right price but couldn't match it).
    """
    by_key = {v.key: v for v in spec.variables}
    context = f"Decision: {spec.title}. Options: {'; '.join(spec.options)}."
    questions = []
    for k in keys:
        if k not in by_key:
            continue
        var = by_key[k]
        about = f" About this figure: {var.note}" if var.note else ""
        questions.append(
            f"What is the current {var.label.lower()}? {context} "
            f"Last known: {fmt(var.value, var.unit)} (as of {since:%d %b %Y}).{about}"
        )
    return questions


async def execute_recheck(
    run: Run,
    *,
    watch: WatchRow,
    db: Database,
    provider: Provider,
    models: ModelsConfig,
    settings: Settings,
) -> CheckRow:
    """Re-research the watched inputs, recompute, compare, store the check, maybe alert."""
    assert watch.id is not None
    now = datetime.now(UTC)
    await run.emit(
        "run.started",
        question=run.question,
        mode="recheck",
        watch_id=watch.id,
        provider=watch.provider,
        preset=watch.preset,
    )
    since = watch.last_checked_at or watch.created_at
    # Schedule the next check first, so a failing check can't retry in a tight loop.
    watch.next_check_at = now + timedelta(days=watch.every_days)
    watch.last_checked_at = now
    db.save_watch(watch)
    try:
        spec = DecisionSpec.model_validate_json(watch.spec)
        old_spec = spec.model_copy(deep=True)
        old_sources = [SourceRef.model_validate(s) for s in json.loads(watch.sources)]
        keys: list[str] = json.loads(watch.keys)

        subs = _sub_questions(spec, keys, since)
        await run.emit(
            "plan.ready",
            sub_questions=[
                {"id": f"r{i}", "question": q, "why": "Re-check a watched input"}
                for i, q in enumerate(subs, 1)
            ],
        )
        context = (
            f"# Re-checking a saved decision\n{watch.question}\n"
            f"Decision model: {spec.title}. Find today's figures only."
        )
        results = await asyncio.gather(
            *(
                run_researcher(
                    run,
                    agent=f"researcher-{i}",
                    sub_question=q,
                    context=context,
                    teammates=[o for o in subs if o != q],
                    provider=provider,
                    models=models,
                    max_searches=settings.recheck_max_searches,
                )
                for i, q in enumerate(subs, 1)
            ),
            return_exceptions=True,
        )
        findings: list[tuple[str, ResearchResult]] = []
        for i, (q, result) in enumerate(zip(subs, results, strict=True), 1):
            if isinstance(result, BaseException):
                await run.emit("agent.failed", f"researcher-{i}", error=str(result))
            else:
                findings.append((q, result))
        if not findings:
            raise RuntimeError("Every researcher failed")

        first_id = max((s.id for s in old_sources), default=0) + 1
        notes, new_sources = build_notes(findings, first_id=first_id)
        all_sources = old_sources + new_sources
        run.check_budget()
        touched = await run_updater(
            run,
            spec=spec,
            keys=keys,
            notes=notes,
            sources=new_sources,
            question=watch.question,
            provider=provider,
            models=models,
        )
        unconfirmed: list[str] = []
        by_label = {v.key: v.label for v in spec.variables}
        if touched:
            # Check only the updated numbers: same Variable objects, so labels apply to spec.
            subset = DecisionSpec(
                template=spec.template, title=spec.title, options=spec.options, variables=touched
            )
            await run_fact_checker(
                run, spec=subset, sources=all_sources, provider=provider, models=models
            )
            # A new figure the fact-checker doubts is not applied: no alerts from shaky data.
            old_by_key = {v.key: v for v in old_spec.variables}
            for i, var in enumerate(spec.variables):
                old = old_by_key[var.key]
                if var.confidence == "uncertain" and var.value != old.value:
                    unconfirmed.append(var.label)
                    spec.variables[i] = old.model_copy()

        await run.emit("agent.started", "engine", task="Recompute the answer", tier=None)
        analysis = analyze(spec)
        kept_sources = _referenced(all_sources, spec)
        await run.emit(
            "decision.ready",
            "engine",
            spec=spec.model_dump(),
            analysis=analysis.model_dump(),
            sources=[s.model_dump() for s in kept_sources],
        )
        outcome = compare(
            old_spec,
            spec,
            old_winner=watch.winner,
            old_margin=watch.margin,
            new_eval=analysis.evaluation,
            threshold=watch.threshold,
            unconfirmed=unconfirmed,
            not_found=[
                by_label[k] for k in keys if k in by_label and k not in {v.key for v in touched}
            ],
        )
        await run.emit(
            "agent.finished",
            "engine",
            winner=outcome.new_winner,
            margin=outcome.new_margin,
            flipped=outcome.flipped,
        )
        check = db.add_check(
            CheckRow(
                watch_id=watch.id,
                run_id=run.id,
                checked_at=now,
                changes=json.dumps([c.model_dump() for c in outcome.changes]),
                winner=outcome.new_winner,
                margin=outcome.new_margin,
                flipped=outcome.flipped,
                alert=outcome.alert,
                message=outcome.message,
                cost_usd=run.total_cost_usd,
            )
        )
        watch.spec = spec.model_dump_json()
        watch.sources = json.dumps([s.model_dump() for s in kept_sources])
        watch.winner, watch.margin = outcome.new_winner, outcome.new_margin
        db.save_watch(watch)
        await run.emit(
            "recheck.result", watch_id=watch.id, check_id=check.id, **outcome.model_dump()
        )
        await run.emit("run.finished", total_cost_usd=run.total_cost_usd)
        return check
    except Exception as exc:
        logger.exception("Re-check of watch %s failed", watch.id)
        check = db.add_check(
            CheckRow(
                watch_id=watch.id,
                run_id=run.id,
                checked_at=now,
                winner=watch.winner,
                margin=watch.margin,
                message="The re-check failed; the saved answer is unchanged.",
                cost_usd=run.total_cost_usd,
                error=f"{type(exc).__name__}: {exc}",
            )
        )
        await run.emit("run.failed", error=f"{type(exc).__name__}: {exc}")
        return check
