"""The provider interface every model provider implements.

Agents talk to models only through this interface, so a provider (Anthropic,
OpenAI, ...) can be swapped without touching agent code. See ADR 0002.
"""

from collections.abc import AsyncIterator
from typing import Literal, Protocol

from pydantic import BaseModel

from app.config import Tier


class Source(BaseModel):
    url: str
    title: str
    page_age: str | None = None


class Citation(BaseModel):
    url: str
    title: str
    cited_text: str


class AnswerSegment(BaseModel):
    """A piece of the answer and the sources that back it (may be none)."""

    text: str
    citations: list[Citation] = []


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    web_searches: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
            web_searches=self.web_searches + other.web_searches,
        )


class ResearchResult(BaseModel):
    provider: str
    model: str
    segments: list[AnswerSegment]
    sources: list[Source]
    usage: Usage
    stop_reason: str | None = None
    latency_ms: int = 0


# Events a provider emits while it works. The agent turns these into run events.


class SearchStarted(BaseModel):
    kind: Literal["search_started"] = "search_started"
    query: str


class SearchResults(BaseModel):
    kind: Literal["search_results"] = "search_results"
    query: str
    results: list[Source]
    error: str | None = None


class TextDelta(BaseModel):
    kind: Literal["text_delta"] = "text_delta"
    text: str


class ResearchDone(BaseModel):
    kind: Literal["done"] = "done"
    result: ResearchResult


ProviderEvent = SearchStarted | SearchResults | TextDelta | ResearchDone

Effort = Literal["low", "medium", "high"]


class StructuredResult[T: BaseModel](BaseModel):
    """A schema-validated answer from a model, plus what it cost."""

    provider: str
    model: str
    output: T
    usage: Usage
    latency_ms: int


class Provider(Protocol):
    name: str

    async def structured[T: BaseModel](
        self,
        *,
        system: str,
        prompt: str,
        tier: Tier,
        output: type[T],
        effort: Effort = "medium",
        max_tokens: int = 8000,
    ) -> StructuredResult[T]:
        """Ask for an answer that must match the `output` schema exactly."""
        ...

    def research(
        self,
        *,
        system: str,
        prompt: str,
        tier: Tier,
        max_searches: int,
        max_tokens: int = 4096,
    ) -> AsyncIterator[ProviderEvent]:
        """Answer a prompt using web search, streaming progress events.

        The last event is always ResearchDone.
        """
        ...
