"""Checks our parsing of a real, recorded Claude web-search response (free to run).

Re-record with: uv run python -m tools.record_fixture
"""

import json
from pathlib import Path

from anthropic.types import Message

from app.providers.anthropic_provider import (
    dedupe_sources,
    segments_from_message,
    sources_from_message,
    usage_from_message,
    web_search_tool,
)

FIXTURE = Path(__file__).parent / "fixtures" / "research_message.json"


def load() -> Message:
    return Message.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_answer_has_text_and_citations() -> None:
    segments = segments_from_message(load())
    assert "".join(s.text for s in segments).strip()
    citations = [c for s in segments for c in s.citations]
    assert citations, "a direct web search answer must include citations"
    assert all(c.url.startswith("http") for c in citations)


def test_every_citation_points_to_a_search_result() -> None:
    message = load()
    source_urls = {s.url for s in sources_from_message(message)}
    cited_urls = {c.url for s in segments_from_message(message) for c in s.citations}
    assert cited_urls <= source_urls


def test_usage_counts_searches() -> None:
    usage = usage_from_message(load())
    assert usage.input_tokens > 0
    assert usage.output_tokens > 0
    assert usage.web_searches >= 1


def test_sources_are_deduplicated() -> None:
    sources = dedupe_sources(sources_from_message(load()))
    assert len({s.url for s in sources}) == len(sources)


def test_search_is_called_directly_so_citations_work() -> None:
    assert web_search_tool(3)["allowed_callers"] == ["direct"]
