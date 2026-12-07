"""Devil's advocate agent: the strongest honest case for the option that lost."""

from pydantic import BaseModel, Field

from app.agents.common import SECURITY_RULE, notes_block, record_call
from app.agents.writer import Point, SourceRef
from app.config import ModelsConfig
from app.providers.base import Provider
from app.runs import Run

AGENT = "devils-advocate"


class Advocacy(BaseModel):
    headline: str = Field(description="The case for the other option, in one sentence")
    points: list[Point] = Field(description="2 to 4 strongest arguments, each with [S#] if sourced")
    what_would_change_it: list[str] = Field(
        description="1 to 3 concrete conditions under which the other option wins"
    )


class AdvocateResult(BaseModel):
    case_for: str
    advocacy: Advocacy


SYSTEM_PROMPT = f"""You are the devil's advocate on a decision team.
The decision model favors one option. Make the strongest honest case for the OTHER option.

- Use the research notes and cite [S#] numbers where you can. Never invent facts or sources.
- Focus on what the model may miss: risks, flexibility, personal factors, numbers that may
  change. Use the tipping points: say what would have to be true for the other option to win.
- Be concrete and fair. No straw men. Plain language. Short points.

{SECURITY_RULE}"""


async def run_devils_advocate(
    run: Run,
    *,
    context: str,
    notes: str,
    decision: str,
    case_for: str,
    sources: list[SourceRef],
    provider: Provider,
    models: ModelsConfig,
) -> AdvocateResult:
    await run.emit("agent.started", AGENT, task=f"Argue for: {case_for}", tier="balanced")
    result = await provider.structured(
        system=SYSTEM_PROMPT,
        prompt=(
            f"{context}\n\n# Research notes\n{notes_block(notes)}\n\n"
            f"# Decision model result (computed by code)\n{decision}\n\nArgue for: {case_for}"
        ),
        tier="balanced",
        output=Advocacy,
        effort="medium",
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
    advocacy = result.output
    known = {s.id for s in sources}
    for point in advocacy.points:
        point.source_ids = [s for s in point.source_ids if s in known]
    final = AdvocateResult(case_for=case_for, advocacy=advocacy)
    await run.emit("advocate.ready", AGENT, **final.model_dump())
    await run.emit("agent.finished", AGENT, case_for=case_for)
    return final
