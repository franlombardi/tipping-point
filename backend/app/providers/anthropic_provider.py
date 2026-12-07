"""Claude implementation of the provider interface.

Uses the official `anthropic` SDK, server-side web search, and citations.
"""

import time
from collections.abc import AsyncIterator
from typing import Any

from anthropic import AsyncAnthropic
from anthropic.types import Message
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

WEB_SEARCH_TOOL = "web_search_20260318"
# A long search turn can pause; we resume it at most this many times.
MAX_CONTINUATIONS = 3


def web_search_tool(max_searches: int) -> dict[str, Any]:
    """Web search, called directly by the model.

    Without allowed_callers=["direct"], this tool version lets the model run searches
    from inside a code sandbox, and those results come back with no citations.
    Found by recording a real response (tests/fixtures/research_message.json).
    """
    return {
        "type": WEB_SEARCH_TOOL,
        "name": "web_search",
        "max_uses": max_searches,
        "allowed_callers": ["direct"],
    }


def elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def usage_from_message(message: Message) -> Usage:
    u = message.usage
    return Usage(
        input_tokens=u.input_tokens,
        output_tokens=u.output_tokens,
        cache_read_tokens=u.cache_read_input_tokens or 0,
        cache_write_tokens=u.cache_creation_input_tokens or 0,
        web_searches=u.server_tool_use.web_search_requests if u.server_tool_use else 0,
    )


def segments_from_message(message: Message) -> list[AnswerSegment]:
    """Turn the text blocks of a response into answer segments with citations."""
    segments: list[AnswerSegment] = []
    for block in message.content:
        if block.type != "text":
            continue
        citations = [
            Citation(url=c.url, title=c.title or c.url, cited_text=c.cited_text)
            for c in (block.citations or [])
            if c.type == "web_search_result_location"
        ]
        segments.append(AnswerSegment(text=block.text, citations=citations))
    return segments


def sources_from_message(message: Message) -> list[Source]:
    sources: list[Source] = []
    for block in message.content:
        if block.type == "web_search_tool_result" and isinstance(block.content, list):
            sources.extend(
                Source(url=r.url, title=r.title, page_age=r.page_age) for r in block.content
            )
    return sources


def dedupe_sources(sources: list[Source]) -> list[Source]:
    seen: dict[str, Source] = {}
    for s in sources:
        seen.setdefault(s.url, s)
    return list(seen.values())


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, client: AsyncAnthropic, models: ModelsConfig, preset: str) -> None:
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
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
        tools: list[Any] = [web_search_tool(max_searches)]
        usage = Usage()
        segments: list[AnswerSegment] = []
        sources: list[Source] = []
        queries: dict[str, str] = {}  # tool_use_id -> query
        stop_reason: str | None = None

        for _ in range(MAX_CONTINUATIONS + 1):
            async with self._client.messages.stream(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,  # type: ignore[arg-type]
                tools=tools,
            ) as stream:
                async for event in stream:
                    if event.type == "text":
                        yield TextDelta(text=event.text)
                    elif event.type == "content_block_stop":
                        block = event.content_block
                        if block.type == "server_tool_use" and block.name == "web_search":
                            query = str(block.input.get("query", ""))
                            queries[block.id] = query
                            yield SearchStarted(query=query)
                        elif block.type == "web_search_tool_result":
                            query = queries.get(block.tool_use_id, "")
                            if isinstance(block.content, list):
                                results = [
                                    Source(url=r.url, title=r.title, page_age=r.page_age)
                                    for r in block.content
                                ]
                                yield SearchResults(query=query, results=results)
                            else:
                                yield SearchResults(
                                    query=query, results=[], error=block.content.error_code
                                )
                final = await stream.get_final_message()

            usage = usage + usage_from_message(final)
            segments.extend(segments_from_message(final))
            sources.extend(sources_from_message(final))
            stop_reason = final.stop_reason
            if final.stop_reason != "pause_turn":
                break
            # Resume a paused turn by sending back what the model produced so far.
            messages.append({"role": "assistant", "content": final.content})

        yield ResearchDone(
            result=ResearchResult(
                provider=self.name,
                model=model,
                segments=segments,
                sources=dedupe_sources(sources),
                usage=usage,
                stop_reason=stop_reason,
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
        """One call whose answer is constrained to a JSON schema (structured outputs).

        The SDK turns the Pydantic model into a JSON schema, the API guarantees the
        reply matches it, and the SDK validates it back into the model.
        """
        model = self._models.model_for(tier, self.name, self._preset)
        started = time.perf_counter()
        message = await self._client.messages.parse(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_format=output,
            output_config={"effort": effort},
        )
        if message.stop_reason == "refusal":
            raise RuntimeError(f"{model} declined this request")
        if message.stop_reason == "max_tokens" or message.parsed_output is None:
            raise RuntimeError(f"{model} did not return a complete structured answer")
        return StructuredResult[T](
            provider=self.name,
            model=model,
            output=message.parsed_output,
            usage=usage_from_message(message),
            latency_ms=elapsed_ms(started),
        )
