"""Fact-checker agent: re-checks each sourced number against what its sources actually say.

It sees the quoted source text (not just the modeler's summary) and labels each number
verified, likely or uncertain. It may correct a number, but code applies a correction
only if it points to a real source.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.agents.common import SECURITY_RULE, record_call
from app.agents.writer import SourceRef
from app.config import ModelsConfig
from app.engine.spec import DecisionSpec
from app.providers.base import Provider
from app.runs import Run

AGENT = "fact-checker"

Verdict = Literal["verified", "likely", "uncertain"]


class Check(BaseModel):
    key: str
    verdict: Verdict
    reason: str = Field(description="One short sentence a non-expert understands")
    corrected_value: float | None = Field(description="Only if the sources clearly say otherwise")
    corrected_source_ids: list[int] = Field(description="[S#] backing the correction, else []")


class FactCheck(BaseModel):
    checks: list[Check]


class AppliedCheck(BaseModel):
    key: str
    label: str
    verdict: Verdict
    reason: str
    before: float
    after: float


SYSTEM_PROMPT = f"""You are a strict fact-checker for a decision model.
For each number, compare it with the quoted text of its sources.

- verified: an official or primary source (government, regulator, the company itself) states
  this number, or one it follows from directly, and it is current.
- likely: a reputable secondary source supports it, or it is a fair reading of the sources.
- uncertain: the sources don't really support it, disagree, or may be out of date.

If the sources clearly give a different number, set corrected_value and the [S#] that says so.
Otherwise corrected_value is null. Judge only from the quotes given; do not use memory.

{SECURITY_RULE}"""


def _quote_line(s: SourceRef) -> str:
    dated = f", {s.page_age}" if s.page_age else ""
    quotes = " | ".join(f'"{q}"' for q in s.quotes)
    return f"  [S{s.id}] {s.title} ({s.url}{dated}): {quotes}"


def check_prompt(spec: DecisionSpec, sources: list[SourceRef]) -> str | None:
    by_id = {s.id: s for s in sources}
    blocks: list[str] = []
    for v in spec.variables:
        if not v.source_ids or v.confidence != "likely":
            continue
        quotes = "\n".join(_quote_line(by_id[sid]) for sid in v.source_ids if sid in by_id)
        claim = f"{v.label} = {v.value:g} ({v.unit})"
        blocks.append(f"- key: {v.key}\n  claim: {claim}\n  note: {v.note}\n{quotes}")
    return "# Numbers to check\n" + "\n".join(blocks) if blocks else None


def apply_checks(
    spec: DecisionSpec, checks: list[Check], sources: list[SourceRef]
) -> list[AppliedCheck]:
    """Update confidence (and, if backed by a real source, the value) for each checked number."""
    known = {s.id for s in sources}
    by_key = {v.key: v for v in spec.variables}
    applied: list[AppliedCheck] = []
    for check in checks:
        var = by_key.get(check.key)
        if var is None or var.confidence != "likely":
            continue  # only sourced numbers are checkable; ignore anything else
        before = var.value
        backing = [s for s in check.corrected_source_ids if s in known]
        if check.corrected_value is not None and backing and check.corrected_value != var.value:
            var.value = check.corrected_value
            var.min = min(var.min, var.value)
            var.max = max(var.max, var.value)
            var.source_ids = list(dict.fromkeys([*backing, *var.source_ids]))
            var.note = f"Corrected by the fact-checker from {before:g}. {check.reason}"
        var.confidence = check.verdict
        applied.append(
            AppliedCheck(
                key=var.key,
                label=var.label,
                verdict=check.verdict,
                reason=check.reason,
                before=before,
                after=var.value,
            )
        )
    return applied


async def run_fact_checker(
    run: Run,
    *,
    spec: DecisionSpec,
    sources: list[SourceRef],
    provider: Provider,
    models: ModelsConfig,
) -> list[AppliedCheck]:
    await run.emit("agent.started", AGENT, task="Check every sourced number", tier="balanced")
    prompt = check_prompt(spec, sources)
    applied: list[AppliedCheck] = []
    if prompt is not None:
        result = await provider.structured(
            system=SYSTEM_PROMPT, prompt=prompt, tier="balanced", output=FactCheck, effort="medium"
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
        applied = apply_checks(spec, result.output.checks, sources)
    await run.emit("facts.checked", AGENT, checks=[a.model_dump() for a in applied])
    counts = {
        c: sum(1 for a in applied if a.verdict == c) for c in ("verified", "likely", "uncertain")
    }
    await run.emit(
        "agent.finished",
        AGENT,
        counts=counts,
        corrected=sum(1 for a in applied if a.before != a.after),
    )
    return applied
