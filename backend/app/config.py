"""App settings and the model tier configuration.

Settings come from environment variables (or backend/.env).
Model choices come from config/models.yaml, so no model name lives in the code.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
MODELS_FILE = BACKEND_DIR / "config" / "models.yaml"

Tier = Literal["fast", "balanced", "smart"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    anthropic_api_key: str = ""
    openai_api_key: str = ""
    model_provider: str = "anthropic"
    model_preset: str = "balanced"
    run_budget_usd: float = 1.00
    # Per researcher. A run has up to max_researchers researchers.
    research_max_searches: int = 3
    max_researchers: int = 4
    # How long a run waits for answers to clarifying questions before going on.
    answer_timeout_s: float = 900
    database_path: Path = BACKEND_DIR / "data" / "decision_agent.db"
    # Keep track: how often the scheduler looks for due re-checks, and a daily spending cap.
    scheduler_enabled: bool = True
    scheduler_poll_s: float = 300
    recheck_daily_budget_usd: float = 0.50
    recheck_max_searches: int = 2


class Price(BaseModel):
    input: float
    output: float
    # Price of tokens read from the prompt cache, when the provider lists one.
    cached_input: float | None = None


class ProviderConfig(BaseModel):
    presets: dict[str, dict[Tier, str]]
    prices: dict[str, Price]
    tool_prices: dict[str, float]


class ModelsConfig(BaseModel):
    default_provider: str
    default_preset: str
    providers: dict[str, ProviderConfig]
    # A mix serves each tier from a different provider, e.g. {fast: anthropic, ...}.
    mixes: dict[str, dict[Tier, str]] = {}

    def choices(self) -> list[str]:
        """Every provider choice a run can use: real providers with presets, then mixes."""
        real = [name for name, p in self.providers.items() if p.presets]
        return real + list(self.mixes)

    def model_for(self, tier: Tier, provider: str, preset: str) -> str:
        """Return the pinned model ID that fills a tier for a provider and preset."""
        try:
            return self.providers[provider].presets[preset][tier]
        except KeyError as exc:
            raise ValueError(
                f"No model configured for tier={tier!r}, provider={provider!r}, preset={preset!r}"
            ) from exc

    def price_for(self, provider: str, model: str) -> Price:
        try:
            return self.providers[provider].prices[model]
        except KeyError as exc:
            raise ValueError(f"No price configured for {provider}/{model}") from exc


def load_models_config(path: Path = MODELS_FILE) -> ModelsConfig:
    with path.open(encoding="utf-8") as f:
        return ModelsConfig.model_validate(yaml.safe_load(f))


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_models_config() -> ModelsConfig:
    return load_models_config()
