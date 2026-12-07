"""The OpenAI adapter, the provider router and the settings options (no API calls)."""

from typing import Any

import httpx
import pytest
from openai.types.responses import Response

from app.config import Settings, load_models_config
from app.cost import cost_usd
from app.estimate import options
from app.providers.base import SearchResults, SearchStarted, Usage
from app.providers.factory import ProviderUnavailable, RoutingProvider, make_factory
from app.providers.openai_provider import (
    OpenAIProvider,
    refusal_from,
    search_events,
    segments_from_response,
    sources_from_response,
    usage_from_response,
)
from tests.fakes import FakeProvider

TEXT = (
    "Georgia charges an annual EV fee. "
    "It is about $238 for 2026 ([dor.georgia.gov](https://dor.georgia.gov/ev)). "
    "Leases are taxed differently ([a.com](https://a.com/x))([b.com](https://b.com/y))."
)


def span(link: str) -> tuple[int, int]:
    start = TEXT.index(link)
    return start, start + len(link)


def annotation(link: str, url: str, title: str) -> dict[str, Any]:
    start, end = span(link)
    return {
        "type": "url_citation",
        "start_index": start,
        "end_index": end,
        "url": url,
        "title": title,
    }


def response(output: list[dict[str, Any]], **extra: Any) -> Response:
    return Response.model_validate(
        {
            "id": "resp_1",
            "object": "response",
            "created_at": 0,
            "model": "gpt-6-luna",
            "status": "completed",
            "parallel_tool_calls": True,
            "tool_choice": "auto",
            "tools": [],
            "output": output,
            **extra,
        }
    )


SEARCH = {
    "type": "web_search_call",
    "id": "ws_1",
    "status": "completed",
    "action": {
        "type": "search",
        "query": "Georgia EV registration fee",
        "sources": [
            {"type": "url", "url": "https://dor.georgia.gov/ev"},
            {"type": "url", "url": "https://www.example.com/unused"},
        ],
    },
}
MESSAGE = {
    "type": "message",
    "id": "msg_1",
    "role": "assistant",
    "status": "completed",
    "content": [
        {
            "type": "output_text",
            "text": TEXT,
            "annotations": [
                annotation(
                    "([dor.georgia.gov](https://dor.georgia.gov/ev))",
                    "https://dor.georgia.gov/ev",
                    "EV fees",
                ),
                annotation("([a.com](https://a.com/x))", "https://a.com/x", "A"),
                annotation("([b.com](https://b.com/y))", "https://b.com/y", "B"),
            ],
        }
    ],
}
USAGE = {
    "input_tokens": 1000,
    "input_tokens_details": {"cached_tokens": 200, "cache_write_tokens": 0},
    "output_tokens": 300,
    "output_tokens_details": {"reasoning_tokens": 120},
    "total_tokens": 1300,
}


def test_citation_links_become_segments_like_claude() -> None:
    segments = segments_from_response(response([SEARCH, MESSAGE]))
    text = "".join(s.text for s in segments)
    assert "](https://" not in text, "inline markdown links are removed from the notes"
    first, second = segments[0], segments[1]
    assert first.citations[0].url == "https://dor.georgia.gov/ev"
    assert first.citations[0].cited_text == (
        "Georgia charges an annual EV fee. It is about $238 for 2026"
    )
    # Two links in a row back the same claim.
    assert [c.url for c in second.citations] == ["https://a.com/x", "https://b.com/y"]
    assert second.citations[1].cited_text == "Leases are taxed differently"
    assert second.citations[0].cited_text == "Leases are taxed differently"


def test_sources_include_every_page_consulted() -> None:
    sources = sources_from_response(response([SEARCH, MESSAGE]))
    titles = {s.url: s.title for s in sources}
    assert titles["https://dor.georgia.gov/ev"] == "EV fees"
    assert titles["https://www.example.com/unused"] == "example.com"
    assert "https://b.com/y" in titles


def test_usage_separates_cached_tokens_and_counts_searches() -> None:
    usage = usage_from_response(response([SEARCH, MESSAGE], usage=USAGE))
    assert usage == Usage(
        input_tokens=800, output_tokens=300, cache_read_tokens=200, web_searches=1
    )


def test_cached_tokens_use_the_listed_cached_price() -> None:
    models = load_models_config()
    usage = Usage(input_tokens=800, output_tokens=300, cache_read_tokens=200, web_searches=1)
    # gpt-6-luna: 0.10 in, 0.01 cached, 0.50 out per million; $10 per 1,000 searches.
    expected = (800 * 0.10 + 200 * 0.01 + 300 * 0.50) / 1e6 + 0.01
    assert cost_usd(usage, provider="openai", model="gpt-6-luna", models=models) == round(
        expected, 6
    )


def test_search_call_becomes_map_events() -> None:
    item = response([SEARCH]).output[0]
    events = search_events(item)  # type: ignore[arg-type]
    assert isinstance(events[0], SearchStarted)
    assert events[0].query == "Georgia EV registration fee"
    assert isinstance(events[1], SearchResults)
    assert len(events[1].results) == 2
    assert events[1].error is None


def test_refusal_is_detected() -> None:
    refused = {
        "type": "message",
        "id": "msg_2",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "refusal", "refusal": "I can't help with that."}],
    }
    assert refusal_from(response([refused])) == "I can't help with that."
    assert refusal_from(response([MESSAGE])) is None


def test_every_agent_schema_works_in_openai_strict_mode() -> None:
    from openai.lib._pydantic import to_strict_json_schema

    from app.agents.devils_advocate import Advocacy
    from app.agents.fact_checker import FactCheck
    from app.agents.intake import IntakeResult
    from app.agents.modeler import ModelDraft
    from app.agents.planner import Plan
    from app.agents.writer import WrittenAnswer

    for model in (IntakeResult, Plan, ModelDraft, FactCheck, Advocacy, WrittenAnswer):
        assert to_strict_json_schema(model)["type"] == "object"


async def test_router_sends_each_tier_to_its_provider() -> None:
    from app.agents.planner import Plan

    claude, openai = FakeProvider(), FakeProvider()
    router = RoutingProvider("mixed", {"fast": claude, "balanced": openai, "smart": claude})
    await router.structured(system="s", prompt="p", tier="balanced", output=Plan)
    assert len(openai.structured_calls) == 1
    assert claude.structured_calls == []


def test_factory_needs_the_right_keys() -> None:
    models = load_models_config()
    factory = make_factory(Settings(anthropic_api_key="a", openai_api_key=""), models)
    assert factory("anthropic", "balanced").name == "anthropic"
    with pytest.raises(ProviderUnavailable, match="OPENAI_API_KEY"):
        factory("openai", "balanced")
    with pytest.raises(ProviderUnavailable, match="OPENAI_API_KEY"):
        factory("mixed", "balanced")
    with pytest.raises(ProviderUnavailable, match="Unknown"):
        factory("nope", "balanced")
    both = make_factory(Settings(anthropic_api_key="a", openai_api_key="o"), models)
    assert isinstance(both("openai", "balanced"), OpenAIProvider)
    assert both("mixed", "balanced").name == "mixed"


def test_options_list_choices_with_costs_and_availability() -> None:
    choices = {o.choice: o for o in options(load_models_config(), {"anthropic": True})}
    assert list(choices) == ["anthropic", "openai", "mixed"]
    assert choices["anthropic"].available
    assert not choices["openai"].available
    claude = {p.preset: p for p in choices["anthropic"].presets}
    assert claude["lowest_cost"].estimated_cost_usd < claude["balanced"].estimated_cost_usd
    assert claude["balanced"].estimated_cost_usd < claude["best_quality"].estimated_cost_usd
    # The measured run cost $0.30; the estimate should land close to it.
    assert 0.2 <= claude["balanced"].estimated_cost_usd <= 0.4
    mixed = {p.preset: p for p in choices["mixed"].presets}
    assert mixed["balanced"].models["balanced"].startswith("openai/")


async def test_run_with_an_unknown_provider_is_rejected(client: httpx.AsyncClient) -> None:
    from app.main import app, get_provider

    def factory() -> Any:
        def build(choice: str, preset: str) -> Any:
            raise ProviderUnavailable(f"Unknown provider {choice!r}")

        return build

    app.dependency_overrides[get_provider] = factory
    r = await client.post("/runs", json={"question": "Lease or buy?", "provider": "nope"})
    assert r.status_code == 422
