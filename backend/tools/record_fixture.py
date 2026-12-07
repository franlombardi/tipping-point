"""Record one real web-search response as a test fixture.

Run from backend/:  uv run python -m tools.record_fixture
Costs a few cents. Tests then check our parsing against real API output for free.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from anthropic import AsyncAnthropic

from app.agents.researcher import SYSTEM_PROMPT
from app.config import get_models_config, get_settings
from app.providers.anthropic_provider import web_search_tool

REDACTED_KEYS = {"encrypted_content", "encrypted_index", "signature"}


def _redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: ("<redacted>" if k in REDACTED_KEYS else _redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redact(x) for x in obj]
    return obj


FIXTURE = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "research_message.json"
QUESTION = "What is the current federal funds target rate range, and when was it last changed?"


async def main() -> None:
    settings = get_settings()
    model = get_models_config().model_for("fast", "anthropic", settings.model_preset)
    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    message = await client.messages.create(
        model=model,
        max_tokens=2048,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": QUESTION}],
        tools=[web_search_tool(2)],  # type: ignore[list-item]
    )
    # Opaque encrypted blobs are only needed to continue a conversation; drop them.
    data = _redact(message.model_dump(mode="json"))
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    u = message.usage
    print(f"Saved {FIXTURE.name}: stop_reason={message.stop_reason}, model={message.model}")
    print(
        f"tokens in={u.input_tokens} out={u.output_tokens}, searches="
        f"{u.server_tool_use.web_search_requests if u.server_tool_use else 0}"
    )


if __name__ == "__main__":
    asyncio.run(main())
