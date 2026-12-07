"""A scripted provider for free, repeatable tests (no API calls)."""

from collections.abc import AsyncIterator

from app.config import Tier
from app.providers.base import (
    AnswerSegment,
    Citation,
    ProviderEvent,
    ResearchDone,
    ResearchResult,
    SearchResults,
    SearchStarted,
    Source,
    TextDelta,
    Usage,
)

IRS = Source(url="https://www.irs.gov/credits", title="IRS clean vehicle credits")


class FakeProvider:
    name = "anthropic"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict[str, object]] = []

    async def research(
        self,
        *,
        system: str,
        prompt: str,
        tier: Tier,
        max_searches: int,
        max_tokens: int = 4096,
    ) -> AsyncIterator[ProviderEvent]:
        self.calls.append({"prompt": prompt, "tier": tier, "max_searches": max_searches})
        yield SearchStarted(query="EV tax credit 2026")
        yield SearchResults(query="EV tax credit 2026", results=[IRS])
        if self.fail:
            raise RuntimeError("search backend exploded")
        yield TextDelta(text="Leasing ")
        yield TextDelta(text="can be cheaper.")
        yield ResearchDone(
            result=ResearchResult(
                provider="anthropic",
                model="claude-haiku-5-5",
                segments=[
                    AnswerSegment(text="Leasing "),
                    AnswerSegment(
                        text="can be cheaper.",
                        citations=[Citation(url=IRS.url, title=IRS.title, cited_text="...")],
                    ),
                ],
                sources=[IRS],
                usage=Usage(input_tokens=10_000, output_tokens=1_000, web_searches=2),
                stop_reason="end_turn",
            )
        )
