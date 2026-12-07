"""List each provider's current models and compare them with config/models.yaml.

Run from backend/:  uv run python -m tools.check_models
Free (listing models costs nothing). It flags:
- models newer than the ones we use in the same family (candidates to try with the evals),
- models we use that the provider marks deprecated or retiring,
- models we use that the provider no longer lists.
It never edits models.yaml: a new model is adopted only after it wins on the evals.
"""

import asyncio
from datetime import UTC, datetime

from anthropic import AsyncAnthropic
from openai import AsyncOpenAI
from pydantic import BaseModel

from app.config import ModelsConfig, get_models_config, get_settings

# OpenAI lists every kind of model (images, audio, embeddings). Text models start with these.
OPENAI_TEXT_PREFIXES = ("gpt-", "o")
OPENAI_SKIP = ("audio", "realtime", "live", "image", "transcribe", "tts", "search", "embedding")


class Listed(BaseModel):
    id: str
    created: datetime
    line: str | None = None  # model family, e.g. "opus" (Anthropic lists it)
    deprecated: bool = False
    retires_at: datetime | None = None


class Report(BaseModel):
    provider: str
    new: list[str]
    deprecated: list[str]
    missing: list[str]


def configured_models(models: ModelsConfig, provider: str) -> set[str]:
    presets = models.providers[provider].presets
    return {model for preset in presets.values() for model in preset.values()}


def is_newer(m: Listed, ours: list[Listed]) -> bool:
    """Newer than every model we use in its family (or than all of ours, if no family)."""
    same_line = [o for o in ours if m.line and o.line == m.line] or ours
    return bool(same_line) and m.created > max(o.created for o in same_line)


def compare(provider: str, configured: set[str], listed: list[Listed]) -> Report:
    by_id = {m.id: m for m in listed}
    ours = [m for m in listed if m.id in configured]
    return Report(
        provider=provider,
        new=sorted(
            m.id
            for m in listed
            if m.id not in configured and not m.deprecated and is_newer(m, ours)
        ),
        deprecated=sorted(
            m for m in configured if m in by_id and (by_id[m].deprecated or by_id[m].retires_at)
        ),
        missing=sorted(m for m in configured if m not in by_id),
    )


async def list_anthropic(key: str) -> list[Listed]:
    client = AsyncAnthropic(api_key=key)
    return [
        Listed(
            id=m.id,
            created=m.created_at,
            line=m.line,
            deprecated=m.lifecycle != "active",
            retires_at=m.retires_at,
        )
        async for m in client.models.list(lifecycle=["active", "deprecated"])
    ]


def is_openai_text_model(model_id: str) -> bool:
    return model_id.startswith(OPENAI_TEXT_PREFIXES) and not any(
        word in model_id for word in OPENAI_SKIP
    )


async def list_openai(key: str) -> list[Listed]:
    client = AsyncOpenAI(api_key=key)
    return [
        Listed(
            id=m.id,
            created=datetime.fromtimestamp(m.created, UTC),
            deprecated=m.shutdown_date is not None,
        )
        async for m in client.models.list()
        if is_openai_text_model(m.id)
    ]


def print_report(report: Report) -> None:
    print(f"\n== {report.provider} ==")
    print("Newer models to try with the evals:", ", ".join(report.new) or "none")
    if report.deprecated:
        print("WARNING, models we use are deprecated or retiring:", ", ".join(report.deprecated))
    if report.missing:
        print("WARNING, models we use are no longer listed:", ", ".join(report.missing))
    if not report.deprecated and not report.missing:
        print("Every model we use is current.")


async def main() -> None:
    settings = get_settings()
    models = get_models_config()
    listers = {
        "anthropic": (settings.anthropic_api_key, list_anthropic),
        "openai": (settings.openai_api_key, list_openai),
    }
    for provider, (key, lister) in listers.items():
        if not key:
            print(f"\n== {provider} ==\nSkipped: no API key in backend/.env")
            continue
        listed = await lister(key)
        print_report(compare(provider, configured_models(models, provider), listed))


if __name__ == "__main__":
    asyncio.run(main())
