"""Researcher agent: searches the web and answers one sub-question with citations.

Several researchers run in parallel, one per sub-question from the planner. Each
gets only read-only web search, so a malicious page can't make it take actions.
"""

from app.agents.common import SECURITY_RULE, record_call
from app.config import ModelsConfig
from app.providers.base import Provider, ResearchResult
from app.runs import Run

SYSTEM_PROMPT = f"""You are a careful research assistant on a team.
You research ONE sub-question of a larger question, using web search.

How to work:
- Search for authoritative sources. Prefer official and primary sources (government sites,
  regulators, company filings, peer-reviewed research) over blogs and aggregators.
- Every factual claim, number or date must be supported by a cited source.
- Note the date of figures that change over time (rates, prices, rules).
- If sources disagree, say so and explain which you trust more and why.
- If something cannot be verified, say it is uncertain instead of guessing.
- Report findings as short, factual notes for a writer who will combine the team's work.
  Stay on your sub-question. Under 250 words.

{SECURITY_RULE}"""


def research_prompt(context: str, sub_question: str, teammates: list[str]) -> str:
    others = "\n".join(f"- {q}" for q in teammates) or "- (none)"
    return f"""{context}

Teammates are already researching these, so do not search for them:
{others}

Your sub-question: {sub_question}"""


async def run_researcher(
    run: Run,
    *,
    agent: str,
    sub_question: str,
    context: str,
    teammates: list[str],
    provider: Provider,
    models: ModelsConfig,
    max_searches: int,
) -> ResearchResult:
    await run.emit("agent.started", agent, task=sub_question, tier="fast")
    result: ResearchResult | None = None
    async for event in provider.research(
        system=SYSTEM_PROMPT,
        prompt=research_prompt(context, sub_question, teammates),
        tier="fast",
        max_searches=max_searches,
    ):
        if event.kind == "search_started":
            await run.emit("search.started", agent, query=event.query)
        elif event.kind == "search_results":
            await run.emit(
                "search.results",
                agent,
                query=event.query,
                results=[r.model_dump() for r in event.results],
                error=event.error,
            )
        elif event.kind == "done":
            result = event.result

    if result is None:
        raise RuntimeError("Provider finished without a result")

    await record_call(
        run,
        agent,
        provider=result.provider,
        model=result.model,
        usage=result.usage,
        latency_ms=result.latency_ms,
        models=models,
    )
    await run.emit(
        "agent.finished",
        agent,
        segments=[s.model_dump() for s in result.segments],
        sources=[s.model_dump() for s in result.sources],
        stop_reason=result.stop_reason,
    )
    return result
