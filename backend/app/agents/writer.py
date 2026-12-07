"""Writer agent: combines the researchers' notes into one clear, cited answer.

The writer may only cite sources a researcher actually cited. Each source gets a
number ([S1], [S2] ...) and every agent's structured output refers to those numbers.
Code then checks every number: any the writer invented are removed and counted,
so a made-up citation can never reach the user.
"""

from pydantic import BaseModel, Field

from app.agents.common import SECURITY_RULE, record_call
from app.config import ModelsConfig
from app.providers.base import Provider, ResearchResult
from app.runs import Run

AGENT = "writer"


# Quotes kept per source: shown to the fact-checker and used to check citations.
MAX_QUOTES = 5


class SourceRef(BaseModel):
    id: int
    url: str
    title: str
    page_age: str | None = None
    quotes: list[str] = []


class Point(BaseModel):
    text: str = Field(description="One or two plain-language sentences")
    source_ids: list[int] = Field(description="Numbers of the [S#] sources that support it")


class Section(BaseModel):
    heading: str
    points: list[Point]


class WrittenAnswer(BaseModel):
    headline: str = Field(description="The direct answer in one or two sentences")
    sections: list[Section] = Field(description="2 to 4 short sections")
    caveats: list[str] = Field(description="What is uncertain, disputed or depends on the user")
    next_steps: list[str] = Field(description="1 to 4 concrete things the user can do next")


class FinalAnswer(BaseModel):
    answer: WrittenAnswer
    sources: list[SourceRef]
    unsupported_citations: int
    uncited_points: int


def build_notes(findings: list[tuple[str, ResearchResult]]) -> tuple[str, list[SourceRef]]:
    """Number every cited source across researchers and tag the notes with [S#]."""
    registry: dict[str, SourceRef] = {}
    sections: list[str] = []
    for sub_question, result in findings:
        page_age = {s.url: s.page_age for s in result.sources}
        lines: list[str] = []
        for segment in result.segments:
            tags: list[str] = []
            for c in segment.citations:
                ref = registry.get(c.url)
                if ref is None:
                    ref = SourceRef(
                        id=len(registry) + 1,
                        url=c.url,
                        title=c.title,
                        page_age=page_age.get(c.url),
                    )
                    registry[c.url] = ref
                if c.cited_text and c.cited_text not in ref.quotes and len(ref.quotes) < MAX_QUOTES:
                    ref.quotes.append(c.cited_text)
                tag = f"[S{ref.id}]"
                if tag not in tags:
                    tags.append(tag)
            lines.append(segment.text + ("".join(tags) if tags else ""))
        sections.append(f"## Sub-question: {sub_question}\n{''.join(lines).strip()}")

    sources = list(registry.values())
    source_list = "\n".join(
        f"[S{s.id}] {s.title} ({s.url})" + (f", updated {s.page_age}" if s.page_age else "")
        for s in sources
    )
    notes = "\n\n".join(sections) + f"\n\n## Sources\n{source_list or '(none)'}"
    return notes, sources


def finalize(answer: WrittenAnswer, sources: list[SourceRef]) -> FinalAnswer:
    """Drop any source number the writer invented. Numbers stay the same as in the notes,
    so the answer, the decision model and the devil's advocate all share one source list."""
    known = {s.id for s in sources}
    unsupported = 0
    uncited = 0
    for section in answer.sections:
        for point in section.points:
            kept = list(dict.fromkeys(sid for sid in point.source_ids if sid in known))
            unsupported += sum(1 for sid in point.source_ids if sid not in known)
            point.source_ids = kept
            if not kept:
                uncited += 1
    return FinalAnswer(
        answer=answer, sources=sources, unsupported_citations=unsupported, uncited_points=uncited
    )


SYSTEM_PROMPT = f"""You write the final answer for a research team.
You get the user's question, their situation, and research notes in which every claim is
tagged with source numbers like [S3].

Rules:
- Lead with the direct answer. Be specific to the user's situation.
- If a decision model result is given, it was computed by tested code from the numbers
  shown. Your headline must agree with it. Never redo or contradict its math; explain it,
  and mention the tipping points that matter.
- Every factual point lists the numbers of the sources that support it (source_ids).
  Use only numbers from the Sources list. Never invent a source or a number.
- Cite a source only for what that source itself says. Keep each cited point close to the
  research notes' wording. Your own conclusions, comparisons and arithmetic get no source_ids.
- If the notes don't support something, leave it out or put it in caveats.
- Where sources disagree or figures may be outdated, say so in caveats.
- If the topic is marked sensitive (health, legal, large money): inform, don't decide.
  Lay out the options and trade-offs, and make next_steps questions to ask a professional.
- Plain language for a non-expert. Short points. No filler.

{SECURITY_RULE}"""


async def run_writer(
    run: Run,
    *,
    context: str,
    notes: str,
    sources: list[SourceRef],
    provider: Provider,
    models: ModelsConfig,
    decision: str | None = None,
) -> FinalAnswer:
    await run.emit("agent.started", AGENT, task="Write the answer", tier="smart")
    prompt = f"{context}\n\n# Research notes\n{notes}"
    if decision:
        prompt += f"\n\n# Decision model result (computed by code)\n{decision}"
    result = await provider.structured(
        system=SYSTEM_PROMPT,
        prompt=prompt,
        tier="smart",
        output=WrittenAnswer,
        effort="medium",
        max_tokens=16000,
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
    final = finalize(result.output, sources)
    await run.emit(
        "agent.finished",
        AGENT,
        unsupported_citations=final.unsupported_citations,
        uncited_points=final.uncited_points,
    )
    await run.emit("answer.ready", AGENT, **final.model_dump())
    return final
