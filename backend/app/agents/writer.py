"""Writer agent: combines the researchers' notes into one clear, cited answer.

The writer may only cite sources a researcher actually cited. Each source gets a
number ([S1], [S2] ...) and every agent's structured output refers to those numbers.
Code then checks every number: any the writer invented are removed and counted,
so a made-up citation can never reach the user. Code also removes any web link that
is not one of the sources, so a page that plants a link can't get it into the answer.
"""

import re
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from app.agents.common import SECURITY_RULE, notes_block, record_call
from app.config import ModelsConfig
from app.providers.base import Provider, ResearchResult
from app.runs import Run

AGENT = "writer"


# Quotes kept per source: shown to the writer and fact-checker, used to check citations.
MAX_QUOTES = 8
# Each quote is shortened to this many characters in the notes the agents read.
NOTE_QUOTE_CHARS = 300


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
    disagreements: list[Point] = Field(
        description="Where sources or experts disagree, each side cited; [] if they agree"
    )
    caveats: list[str] = Field(description="What is uncertain, disputed or depends on the user")
    next_steps: list[str] = Field(description="1 to 4 concrete things the user can do next")
    professional_questions: list[str] = Field(
        description="Sensitive topics only: 3 to 5 questions to ask a doctor, lawyer or "
        "financial adviser; [] otherwise"
    )


class FinalAnswer(BaseModel):
    answer: WrittenAnswer
    sources: list[SourceRef]
    unsupported_citations: int
    uncited_points: int
    removed_links: int = 0
    unquoted_figures: int = 0
    inform_only: bool = False


def build_notes(
    findings: list[tuple[str, ResearchResult]], first_id: int = 1
) -> tuple[str, list[SourceRef]]:
    """Number every cited source across researchers and tag the notes with [S#].

    first_id lets a re-check number new sources after the ones a saved decision already uses."""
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
                        id=first_id + len(registry),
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
    source_list = "\n".join(_source_entry(s) for s in sources)
    notes = "\n\n".join(sections) + f"\n\n## Sources\n{source_list or '(none)'}"
    return notes, sources


MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\(\s*([^)\s]+)[^)]*\)")
BARE_LINK = re.compile(r"(?:https?://|www\.)[^\s<>()\[\]\"']+", re.IGNORECASE)
LINK_REMOVED = "[link removed]"


def _host(url: str) -> str:
    url = url if "://" in url else f"https://{url}"
    host = (urlparse(url).hostname or "").lower()
    return host.removeprefix("www.")


def strip_unknown_links(text: str, allowed_hosts: set[str]) -> tuple[str, int]:
    """Remove links whose site is not one of the run's sources. Returns (text, removed)."""
    removed = 0

    def markdown(match: re.Match[str]) -> str:
        nonlocal removed
        if _host(match.group(2)) in allowed_hosts:
            return match.group(0)
        removed += 1
        return match.group(1)  # keep the link text, drop the target

    def bare(match: re.Match[str]) -> str:
        nonlocal removed
        url = match.group(0).rstrip(".,;:!?")
        if _host(url) in allowed_hosts:
            return match.group(0)
        removed += 1
        return LINK_REMOVED + match.group(0)[len(url) :]

    text = MARKDOWN_LINK.sub(markdown, text)
    return BARE_LINK.sub(bare, text), removed


def _check_points(points: list[Point], known: set[int]) -> tuple[int, int]:
    unsupported = uncited = 0
    for point in points:
        kept = list(dict.fromkeys(sid for sid in point.source_ids if sid in known))
        unsupported += sum(1 for sid in point.source_ids if sid not in known)
        point.source_ids = kept
        if not kept:
            uncited += 1
    return unsupported, uncited


def _short(quote: str) -> str:
    text = re.sub(r"\s+", " ", quote).strip()
    return text if len(text) <= NOTE_QUOTE_CHARS else text[: NOTE_QUOTE_CHARS - 3] + "..."


def _source_entry(s: SourceRef) -> str:
    """One source in the notes: title, link, date, then the exact text it was cited for.
    The writer sees what each source really says, so it can cite only that."""
    head = f"[S{s.id}] {s.title} ({s.url})" + (f", updated {s.page_age}" if s.page_age else "")
    quotes = "".join(f'\n    quote: "{_short(q)}"' for q in s.quotes)
    return head + (quotes or "\n    (no quoted text)")


# A figure: 7.62, 9,000, 2026. Single digits are skipped (often counts written as words).
FIGURE = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])\d+(?:\.\d+)?")


def figures(text: str) -> set[str]:
    """Numbers in a text, normalized: "9,000" and "9000" match, "7.50" and "7.5" match."""
    found: set[str] = set()
    for raw in FIGURE.findall(text):
        value = raw.replace(",", "")
        if "." in value:
            value = value.rstrip("0").rstrip(".")
        if len(value) > 1 or "." in raw:
            found.add(value)
    return found


def unquoted_figures(points: list[Point], sources: list[SourceRef]) -> int:
    """Cited points with a number that none of their sources' quotes contains.

    Free and deterministic: it can't judge meaning, but a figure that appears in no quote
    is the most common way a citation overstates its source."""
    quotes = {s.id: figures(" ".join(s.quotes)) for s in sources}
    count = 0
    for point in points:
        if not point.source_ids:
            continue
        backed = set().union(*(quotes.get(sid, set()) for sid in point.source_ids))
        if figures(point.text) - backed:
            count += 1
    return count


def finalize(
    answer: WrittenAnswer, sources: list[SourceRef], *, inform_only: bool = False
) -> FinalAnswer:
    """Drop any source number the writer invented and any link that isn't a source.

    Numbers stay the same as in the notes, so the answer, the decision model and the
    devil's advocate all share one source list."""
    known = {s.id for s in sources}
    unsupported = uncited = 0
    for section in answer.sections:
        u, c = _check_points(section.points, known)
        unsupported, uncited = unsupported + u, uncited + c
    u, _ = _check_points(answer.disagreements, known)
    unsupported += u

    hosts = {_host(s.url) for s in sources}
    removed = 0

    def clean(text: str) -> str:
        nonlocal removed
        text, n = strip_unknown_links(text, hosts)
        removed += n
        return text

    answer.headline = clean(answer.headline)
    for point in [p for s in answer.sections for p in s.points] + answer.disagreements:
        point.text = clean(point.text)
    for section in answer.sections:
        section.heading = clean(section.heading)
    answer.caveats = [clean(t) for t in answer.caveats]
    answer.next_steps = [clean(t) for t in answer.next_steps]
    answer.professional_questions = [clean(t) for t in answer.professional_questions]
    if not inform_only:
        answer.professional_questions = []
    cited = [p for s in answer.sections for p in s.points] + answer.disagreements
    return FinalAnswer(
        answer=answer,
        sources=sources,
        unsupported_citations=unsupported,
        uncited_points=uncited,
        removed_links=removed,
        unquoted_figures=unquoted_figures(cited, sources),
        inform_only=inform_only,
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
- The Sources list shows the exact quotes each source was cited for. A cited point may say
  only what those quotes say: every figure, date and name in it must appear in a quote of a
  source it cites. If the notes say more than the quotes, leave the extra out of that point.
- One fact per cited point. Don't join facts from different quotes into one sentence; make
  separate points instead.
- Explanations, background, your own conclusions, comparisons and arithmetic go in their
  own points with no source_ids. Never attach a citation to them.
- If the notes don't support something, leave it out or put it in caveats.
- Where sources disagree or figures may be outdated, say so in caveats.
- If sources or experts disagree on something that matters, add it to disagreements with
  each side cited. Leave disagreements empty when they agree.
- Write only text: never include web addresses or links. The app shows the sources.
- Plain language for a non-expert. Short points. No filler.

{SECURITY_RULE}"""


# Added to the system prompt for sensitive topics (health, legal, large money).
INFORM_RULES = """

This topic is sensitive. Inform, don't decide:
- The headline explains what the evidence says and what it depends on. It never tells the
  user what to do and never picks an option for them.
- If a decision model result is given, describe it as "the numbers favor ..." under the
  stated assumptions, not as advice.
- Lay out the options and their trade-offs evenly.
- Fill professional_questions with 3 to 5 specific questions the user can bring to the
  right professional (doctor, lawyer, financial adviser). next_steps should include
  talking to that professional.
- If anything suggests an emergency, the first next step is to contact emergency services
  or a doctor now."""

NO_PROFESSIONAL_QUESTIONS = "\n\nThis topic is not sensitive: leave professional_questions empty."


def writer_request(
    context: str, notes: str, decision: str | None, inform_only: bool
) -> tuple[str, str]:
    """The writer's (system, prompt). Shared with the evals so they test the real thing."""
    system = SYSTEM_PROMPT + (INFORM_RULES if inform_only else NO_PROFESSIONAL_QUESTIONS)
    prompt = f"{context}\n\n# Research notes\n{notes_block(notes)}"
    if decision:
        prompt += f"\n\n# Decision model result (computed by code)\n{decision}"
    return system, prompt


async def run_writer(
    run: Run,
    *,
    context: str,
    notes: str,
    sources: list[SourceRef],
    provider: Provider,
    models: ModelsConfig,
    decision: str | None = None,
    inform_only: bool = False,
) -> FinalAnswer:
    await run.emit("agent.started", AGENT, task="Write the answer", tier="smart")
    system, prompt = writer_request(context, notes, decision, inform_only)
    result = await provider.structured(
        system=system,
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
    final = finalize(result.output, sources, inform_only=inform_only)
    await run.emit(
        "agent.finished",
        AGENT,
        unsupported_citations=final.unsupported_citations,
        uncited_points=final.uncited_points,
        removed_links=final.removed_links,
        unquoted_figures=final.unquoted_figures,
    )
    await run.emit("answer.ready", AGENT, **final.model_dump())
    return final
