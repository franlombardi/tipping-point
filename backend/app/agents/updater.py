"""Updater agent: reads fresh research and reports today's value of each watched input.

Used by Keep track re-checks. It only reports numbers with the sources that state them;
code decides which ones to apply, and the fact-checker then checks them against quotes.
"""

from pydantic import BaseModel, Field

from app.agents.common import SECURITY_RULE, notes_block, record_call
from app.agents.writer import SourceRef
from app.config import ModelsConfig
from app.engine.spec import DecisionSpec, Variable
from app.engine.summary import fmt
from app.providers.base import Provider
from app.runs import Run

AGENT = "updater"


class Update(BaseModel):
    key: str
    value: float | None = Field(
        description="Today's value in the same unit as before, or null if the notes don't say"
    )
    source_ids: list[int] = Field(description="[S#] that state the value, else []")
    note: str = Field(description="One short sentence: what the source says")


class Updates(BaseModel):
    updates: list[Update]


SYSTEM_PROMPT = f"""You update a saved decision model with today's figures.
For each input listed, read the research notes and give its current value, in exactly the
unit shown, with the [S#] numbers of the sources that state it.

- Use only figures the notes' quotes state. If they don't give a current value for an
  input, return null for it. Never guess and never reuse the old value as if it were new.
- Products and offers roll over. If the notes give the figure for the same item or its
  direct current equivalent (for example the new model year of the same trim), use it and
  say so in the note. If they only give a different item (another trim, another loan
  term), return null.
- Convert only simple units (for example 6.5% stays 6.5, not 0.065).

{SECURITY_RULE}"""


def updater_prompt(spec: DecisionSpec, keys: list[str], notes: str, question: str) -> str:
    by_key = {v.key: v for v in spec.variables}
    lines = [
        f"- key: {k}\n  input: {by_key[k].label} (unit: {by_key[k].unit})\n"
        f"  last known: {fmt(by_key[k].value, by_key[k].unit)}\n"
        f"  about: {by_key[k].note or 'no note'}"
        for k in keys
        if k in by_key
    ]
    options = "\n".join(f"- {o}" for o in spec.options)
    return (
        f"# Saved decision\n{question}\n{spec.title}\n\n# Options\n{options}\n\n"
        "# Inputs to update\n" + "\n".join(lines) + f"\n\n# Research notes\n{notes_block(notes)}"
    )


def apply_updates(
    spec: DecisionSpec, keys: list[str], updates: list[Update], sources: list[SourceRef]
) -> list[Variable]:
    """Apply only sourced updates to watched keys. Returns the variables it updated.

    An update counts only if it names a real source, so the fact-checker can check it.
    Changed inputs become "likely" until the fact-checker labels them.
    """
    known = {s.id for s in sources}
    by_key = {v.key: v for v in spec.variables}
    touched: list[Variable] = []
    for update in updates:
        var = by_key.get(update.key)
        backing = [sid for sid in update.source_ids if sid in known]
        if var is None or update.key not in keys or update.value is None or not backing:
            continue
        var.source_ids = backing
        var.confidence = "likely"
        var.note = update.note
        var.value = update.value
        var.min = min(var.min, var.value)
        var.max = max(var.max, var.value)
        touched.append(var)
    return touched


async def run_updater(
    run: Run,
    *,
    spec: DecisionSpec,
    keys: list[str],
    notes: str,
    sources: list[SourceRef],
    question: str,
    provider: Provider,
    models: ModelsConfig,
) -> list[Variable]:
    await run.emit("agent.started", AGENT, task="Read today's figures", tier="balanced")
    result = await provider.structured(
        system=SYSTEM_PROMPT,
        prompt=updater_prompt(spec, keys, notes, question),
        tier="balanced",
        output=Updates,
        effort="low",
    )
    await record_call(
        run,
        AGENT,
        provider=result.provider,
        model=result.model,
        usage=result.usage,
        latency_ms=result.latency_ms,
        models=models,
    )
    touched = apply_updates(spec, keys, result.output.updates, sources)
    await run.emit(
        "agent.finished",
        AGENT,
        updated=[u.model_dump() for u in result.output.updates],
        applied=[v.key for v in touched],
    )
    return touched
