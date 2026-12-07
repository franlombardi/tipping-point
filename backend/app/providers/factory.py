"""Builds the provider for a run from a provider choice and a preset.

A choice is a real provider ("anthropic", "openai") or a mix from models.yaml, where
each tier is served by a different provider (for example Claude researchers and an
OpenAI fact-checker and devil's advocate).
"""

from collections.abc import AsyncIterator, Callable

from anthropic import AsyncAnthropic
from openai import AsyncOpenAI
from pydantic import BaseModel

from app.config import ModelsConfig, Settings, Tier
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import Effort, Provider, ProviderEvent, StructuredResult
from app.providers.openai_provider import OpenAIProvider

ProviderFactory = Callable[[str, str], Provider]

KEY_NAMES = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}


class ProviderUnavailable(ValueError):
    """The choice is unknown or its API key is missing."""


class RoutingProvider:
    """Sends each tier to its own provider. Results still name the real provider,
    so costs are priced correctly and the map shows who answered."""

    def __init__(self, name: str, routes: dict[Tier, Provider]) -> None:
        self.name = name
        self._routes = routes

    def research(
        self, *, system: str, prompt: str, tier: Tier, max_searches: int, max_tokens: int = 4096
    ) -> AsyncIterator[ProviderEvent]:
        return self._routes[tier].research(
            system=system,
            prompt=prompt,
            tier=tier,
            max_searches=max_searches,
            max_tokens=max_tokens,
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
        return await self._routes[tier].structured(
            system=system,
            prompt=prompt,
            tier=tier,
            output=output,
            effort=effort,
            max_tokens=max_tokens,
        )


def key_for(provider: str, settings: Settings) -> str:
    return {"anthropic": settings.anthropic_api_key, "openai": settings.openai_api_key}.get(
        provider, ""
    )


def providers_needed(choice: str, models: ModelsConfig) -> set[str]:
    if choice in models.mixes:
        return set(models.mixes[choice].values())
    if choice in models.providers:
        return {choice}
    raise ProviderUnavailable(f"Unknown provider {choice!r}")


def make_factory(settings: Settings, models: ModelsConfig) -> ProviderFactory:
    """One SDK client per provider, created on first use and then shared."""
    clients: dict[str, Provider] = {}

    def single(name: str, preset: str) -> Provider:
        cache_key = f"{name}/{preset}"
        if cache_key not in clients:
            key = key_for(name, settings)
            if not key:
                raise ProviderUnavailable(f"{KEY_NAMES[name]} is not set in backend/.env")
            if name == "anthropic":
                clients[cache_key] = AnthropicProvider(AsyncAnthropic(api_key=key), models, preset)
            elif name == "openai":
                clients[cache_key] = OpenAIProvider(AsyncOpenAI(api_key=key), models, preset)
            else:
                raise ProviderUnavailable(f"No adapter for provider {name!r}")
        return clients[cache_key]

    def build(choice: str, preset: str) -> Provider:
        for name in providers_needed(choice, models):
            if preset not in models.providers[name].presets:
                raise ProviderUnavailable(f"No {preset!r} preset for {name}")
        if choice in models.mixes:
            routes: dict[Tier, Provider] = {
                tier: single(name, preset) for tier, name in models.mixes[choice].items()
            }
            return RoutingProvider(choice, routes)
        return single(choice, preset)

    return build
