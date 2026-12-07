"""Turns token usage into dollars, using the prices in config/models.yaml."""

from app.config import ModelsConfig
from app.providers.base import Usage

CACHE_WRITE_MULTIPLIER = 1.25  # 5-minute cache writes
CACHE_READ_MULTIPLIER = 0.10


def cost_usd(usage: Usage, *, provider: str, model: str, models: ModelsConfig) -> float:
    price = models.price_for(provider, model)
    tool_prices = models.providers[provider].tool_prices
    per_million = (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_write_tokens * price.input * CACHE_WRITE_MULTIPLIER
        + usage.cache_read_tokens
        * (
            price.cached_input
            if price.cached_input is not None
            else price.input * CACHE_READ_MULTIPLIER
        )
    )
    searches = usage.web_searches * tool_prices.get("web_search_per_1000", 0.0) / 1000
    return round(per_million / 1_000_000 + searches, 6)
