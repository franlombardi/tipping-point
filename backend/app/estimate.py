"""Estimated cost of one decision run for each provider choice and preset.

The token counts come from a real, measured run (the EV lease vs buy question,
6 Dec 2026, Claude balanced preset), grouped by tier. Prices come from models.yaml,
so the estimate follows any model or price change. It is a guide, not a quote:
OpenAI's reasoning models also spend output tokens on thinking, which this misses.
"""

from pydantic import BaseModel

from app.config import ModelsConfig, Tier
from app.cost import cost_usd
from app.providers.base import Usage

TYPICAL_RUN: dict[Tier, Usage] = {
    # intake, planner, fact-checker, devil's advocate
    "balanced": Usage(input_tokens=12_150, output_tokens=2_520),
    # four researchers, ten searches in total
    "fast": Usage(input_tokens=136_000, output_tokens=9_500, web_searches=10),
    # modeler and writer
    "smart": Usage(input_tokens=16_400, output_tokens=3_450),
}


class PresetOption(BaseModel):
    preset: str
    models: dict[Tier, str]  # "provider/model" for each tier
    estimated_cost_usd: float


class ProviderOption(BaseModel):
    choice: str
    available: bool  # every API key it needs is set
    presets: list[PresetOption]


def estimate(models: ModelsConfig, routes: dict[Tier, str], preset: str) -> PresetOption:
    total = 0.0
    names: dict[Tier, str] = {}
    for tier, usage in TYPICAL_RUN.items():
        provider = routes[tier]
        model = models.model_for(tier, provider, preset)
        names[tier] = f"{provider}/{model}"
        total += cost_usd(usage, provider=provider, model=model, models=models)
    return PresetOption(preset=preset, models=names, estimated_cost_usd=round(total, 2))


def routes_for(choice: str, models: ModelsConfig) -> dict[Tier, str]:
    if choice in models.mixes:
        return models.mixes[choice]
    return {"fast": choice, "balanced": choice, "smart": choice}


def options(models: ModelsConfig, keys: dict[str, bool]) -> list[ProviderOption]:
    result: list[ProviderOption] = []
    for choice in models.choices():
        routes = routes_for(choice, models)
        presets = set.intersection(
            *(set(models.providers[p].presets) for p in set(routes.values()))
        )
        order = list(models.providers[routes["smart"]].presets)
        result.append(
            ProviderOption(
                choice=choice,
                available=all(keys.get(p, False) for p in set(routes.values())),
                presets=[estimate(models, routes, p) for p in order if p in presets],
            )
        )
    return result
