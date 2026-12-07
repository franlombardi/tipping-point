import pytest

from app.config import load_models_config
from app.cost import cost_usd
from app.providers.base import Usage


def test_cost_combines_tokens_and_searches() -> None:
    # Haiku 5.5: $0.10 in / $0.50 out per million; search $10 per 1,000.
    usage = Usage(input_tokens=1_000_000, output_tokens=100_000, web_searches=3)
    cost = cost_usd(
        usage, provider="anthropic", model="claude-haiku-5-5", models=load_models_config()
    )
    assert cost == pytest.approx(0.10 + 0.05 + 0.03)


def test_cache_tokens_are_discounted_and_surcharged() -> None:
    usage = Usage(cache_read_tokens=1_000_000, cache_write_tokens=1_000_000)
    cost = cost_usd(
        usage, provider="anthropic", model="claude-opus-5-5", models=load_models_config()
    )
    # Opus 5.5 input is $4/M: reads at 0.1x, writes at 1.25x.
    assert cost == pytest.approx(0.4 + 5.0)


def test_unknown_model_raises() -> None:
    with pytest.raises(ValueError):
        cost_usd(Usage(), provider="anthropic", model="nope", models=load_models_config())
