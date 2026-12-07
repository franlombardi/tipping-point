"""OpenAI implementation of the provider interface.

Uses the official `openai` SDK and the Responses API: structured outputs through
`responses.parse`, and research through the built-in `web_search` tool. The rest of
the app never knows which provider answered (see ADR 0002 and ADR 0005).
"""

import re
import time
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlparse

from openai import AsyncOpenAI
from openai.types.responses import Response, ResponseFunctionWebSearch
from pydantic import BaseModel

from app.config import ModelsConfig, Tier
from app.providers.base import (
    AnswerSegment,
    Citation,
    Effort,
    ProviderEvent,
    ResearchDone,
    ResearchResult,
    SearchResults,
    SearchStarted,
    Source,
    StructuredResult,
    TextDelta,
    Usage,
)

# Longest passage we keep as the "cited text" for a citation.
MAX_QUOTE_CHARS = 500


def elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def hostname(url: str) -> str:
    return urlparse(url).netloc.removeprefix("www.") or url


def usage_from_response(response: Response) -> Usage:
    """OpenAI counts cached tokens inside input_tokens; we keep them apart, like Claude."""
    u = response.usage
    searches = sum(
        1
        for item in response.output
        if isinstance(item, ResponseFunctionWebSearch) and item.action.type == "search"
    )
    if u is None:
        return Usage(web_searches=searches)
    cached = u.input_tokens_details.cached_tokens if u.input_tokens_details else 0
    return Usage(
        input_tokens=u.input_tokens - cached,
        output_tokens=u.output_tokens,
        cache_read_tokens=cached,
        web_searches=searches,
    )


def _passage(text: str) -> str:
    """What a citation backs: the passage since the previous citation.

    Unlike Claude, OpenAI doesn't return the source's own text for a citation, so this is
    the researcher's wording of what the source says, not a quote from the page.
    The last sentence alone was often a caveat, not the claim (found by the evals).
    """
    passage = re.sub(r"\s+", " ", text).strip().lstrip("-*#.,;:) ").strip()
    if len(passage) <= MAX_QUOTE_CHARS:
        return passage
    cut = passage[-MAX_QUOTE_CHARS:]
    # Start at a sentence boundary when there is one.
    match = re.search(r"(?<=[.!?])\s+", cut)
    return cut[match.end() :] if match else cut


def segments_from_response(response: Response) -> list[AnswerSegment]:
    """Split the answer text at each url_citation.

    OpenAI marks a citation as a character range that holds an inline markdown link,
    like "([example.com](https://...))". We drop that link from the text and attach
    the citation to the text just before it, so the notes look the same as Claude's.
    """
    segments: list[AnswerSegment] = []
    for item in response.output:
        if item.type != "message":
            continue
        for part in item.content:
            if part.type != "output_text":
                continue
            text = part.text
            citations = sorted(
                (a for a in part.annotations if a.type == "url_citation"),
                key=lambda a: a.start_index,
            )
            pos = 0
            for a in citations:
                before = text[pos : a.start_index]
                citation = Citation(url=a.url, title=a.title or hostname(a.url), cited_text="")
                if before.strip() or not segments:
                    citation.cited_text = _passage(before)
                    segments.append(AnswerSegment(text=before.rstrip(), citations=[citation]))
                else:
                    # Two links in a row back the same claim.
                    citation.cited_text = segments[-1].citations[0].cited_text
                    segments[-1].citations.append(citation)
                pos = max(pos, a.end_index)
            rest = text[pos:]
            if rest.strip():
                segments.append(AnswerSegment(text=rest))
    return segments


def sources_from_response(response: Response) -> list[Source]:
    """Every page the model consulted, titled from its citations where we have one."""
    titles: dict[str, str] = {}
    for segment in segments_from_response(response):
        for c in segment.citations:
            titles.setdefault(c.url, c.title)
    urls: list[str] = []
    for item in response.output:
        if isinstance(item, ResponseFunctionWebSearch) and item.action.type == "search":
            urls.extend(s.url for s in item.action.sources or [])
    urls.extend(titles)
    seen: dict[str, Source] = {}
    for url in urls:
        seen.setdefault(url, Source(url=url, title=titles.get(url, hostname(url))))
    return list(seen.values())


def search_events(item: ResponseFunctionWebSearch) -> list[ProviderEvent]:
    """Turn one finished web_search_call into the same events Claude's searches produce."""
    action = item.action
    if action.type != "search":
        return []  # open_page and find_in_page are reading, not new searches
    query = action.query or "; ".join(action.queries or []) or "(search)"
    results = [Source(url=s.url, title=hostname(s.url)) for s in action.sources or []]
    error = None if item.status == "completed" else item.status
    return [SearchStarted(query=query), SearchResults(query=query, results=results, error=error)]


def refusal_from(response: Response) -> str | None:
    for item in response.output:
        if item.type == "message":
            for part in item.content:
                if part.type == "refusal":
                    return part.refusal
    return None


class OpenAIProvider:
    name = "openai"

    def __init__(self, client: AsyncOpenAI, models: ModelsConfig, preset: str) -> None:
        self._client = client
        self._models = models
        self._preset = preset

    async def research(
        self,
        *,
        system: str,
        prompt: str,
        tier: Tier,
        max_searches: int,
        max_tokens: int = 4096,
    ) -> AsyncIterator[ProviderEvent]:
        model = self._models.model_for(tier, self.name, self._preset)
        started = time.perf_counter()
        tools: list[Any] = [{"type": "web_search", "search_context_size": "low"}]
        async with self._client.responses.stream(
            model=model,
            instructions=system,
            input=prompt,
            tools=tools,
            max_tool_calls=max_searches,
            # Reasoning models spend output tokens on thinking, so leave room.
            max_output_tokens=max_tokens * 2,
            reasoning={"effort": "low"},
            include=["web_search_call.action.sources"],
        ) as stream:
            async for event in stream:
                if event.type == "response.output_text.delta":
                    yield TextDelta(text=event.delta)
                elif event.type == "response.output_item.done" and isinstance(
                    event.item, ResponseFunctionWebSearch
                ):
                    for e in search_events(event.item):
                        yield e
            final = await stream.get_final_response()

        yield ResearchDone(
            result=ResearchResult(
                provider=self.name,
                model=model,
                segments=segments_from_response(final),
                sources=sources_from_response(final),
                usage=usage_from_response(final),
                stop_reason=final.status,
                latency_ms=elapsed_ms(started),
            )
        )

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
        """Structured outputs: the SDK sends the Pydantic model as a strict JSON schema."""
        model = self._models.model_for(tier, self.name, self._preset)
        started = time.perf_counter()
        response = await self._client.responses.parse(
            model=model,
            instructions=system,
            input=prompt,
            text_format=output,
            reasoning={"effort": effort},
            max_output_tokens=max_tokens * 2,
        )
        if refusal_from(response):
            raise RuntimeError(f"{model} declined this request")
        if response.status == "incomplete" or response.output_parsed is None:
            raise RuntimeError(f"{model} did not return a complete structured answer")
        return StructuredResult[T](
            provider=self.name,
            model=model,
            output=response.output_parsed,
            usage=usage_from_response(response),
            latency_ms=elapsed_ms(started),
        )
