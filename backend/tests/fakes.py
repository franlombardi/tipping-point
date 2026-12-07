"""A scripted provider for free, repeatable tests (no API calls)."""

from collections.abc import AsyncIterator
from typing import Any

from pydantic import BaseModel

from app.config import Tier, load_models_config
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
    Usage,
)

IRS = Source(url="https://www.irs.gov/credits", title="IRS clean vehicle credits")
DOR = Source(url="https://dor.georgia.gov/ev-fee", title="Georgia EV registration fee")

MODELS = load_models_config()

INTAKE_WITH_QUESTIONS = {
    "mode": "decide",
    "restated_question": "Should I lease or buy an electric car in Georgia?",
    "sensitive": False,
    "sensitive_kind": "none",
    "sensitive_reason": "",
    "used_facts": [],
    "questions": [
        {
            "id": "annual_miles",
            "question": "About how many miles do you drive a year?",
            "why": "Leases charge for extra miles.",
            "options": ["Under 10,000", "10,000 to 15,000", "Over 15,000"],
        }
    ],
}

PLAN = {
    "sub_questions": [
        {"id": "a", "question": "What EV tax credit applies?", "why": "Changes the price."},
        {"id": "b", "question": "What does Georgia charge EV owners?", "why": "Yearly cost."},
        {"id": "c", "question": "What are typical lease terms?", "why": "Lease cost."},
    ]
}

ANSWER = {
    "headline": "Buying is likely cheaper for you.",
    "sections": [
        {
            "heading": "Costs",
            "points": [
                {"text": "The federal credit ended.", "source_ids": [1, 99]},
                {"text": "Georgia charges a yearly EV fee.", "source_ids": [2]},
                {"text": "Your mileage matters most.", "source_ids": []},
            ],
        }
    ],
    "disagreements": [{"text": "Sources differ on resale values.", "source_ids": [1, 2]}],
    "caveats": ["Rates change often."],
    "next_steps": ["Get a lease quote."],
    "professional_questions": ["Ask a tax adviser about credits."],
}


MODEL_DRAFT = {
    "template": "lease_vs_buy",
    "title": "Lease or buy an EV",
    "option_a": "Lease",
    "option_b": "Buy",
    "inputs": [
        {
            "key": "purchase_price",
            "value": 42000,
            "basis": "sourced",
            "source_ids": [1],
            "note": "Typical price.",
        },
        {
            "key": "annual_miles",
            "value": 16000,
            "basis": "user",
            "source_ids": [],
            "note": "You said over 15,000.",
        },
        {
            "key": "sales_tax",
            "value": 6.6,
            "basis": "sourced",
            "source_ids": [2, 99],
            "note": "Georgia TAVT.",
        },
        {"key": "bogus", "value": 1, "basis": "estimate", "source_ids": [], "note": "?"},
    ],
    "criteria": [],
}

FACT_CHECK = {
    "checks": [
        {
            "key": "purchase_price",
            "verdict": "verified",
            "reason": "Stated by the source.",
            "corrected_value": None,
            "corrected_source_ids": [],
        },
        {
            "key": "sales_tax",
            "verdict": "verified",
            "reason": "Georgia TAVT is 7%.",
            "corrected_value": 7.0,
            "corrected_source_ids": [2],
        },
        {
            "key": "annual_miles",
            "verdict": "uncertain",
            "reason": "Not in sources.",
            "corrected_value": None,
            "corrected_source_ids": [],
        },
    ]
}

# A re-check: the updater reads today's price from the newly numbered source [S3].
UPDATES = {
    "updates": [
        {"key": "purchase_price", "value": 30000, "source_ids": [3], "note": "Now $30,000."},
        {"key": "sales_tax", "value": None, "source_ids": [], "note": "Not stated."},
        {"key": "annual_miles", "value": 99999, "source_ids": [3], "note": "Not watched."},
    ]
}

ADVOCACY = {
    "headline": "Leasing keeps you flexible.",
    "points": [{"text": "Battery tech improves fast.", "source_ids": [1, 42]}],
    "what_would_change_it": ["You drive under 10,000 miles a year."],
}


class FakeProvider:
    name = "anthropic"

    def __init__(
        self,
        *,
        intake: dict[str, Any] | None = None,
        fail_research_on: tuple[str, ...] = (),
        outputs: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.outputs: dict[str, dict[str, Any]] = {
            "IntakeResult": intake if intake is not None else INTAKE_WITH_QUESTIONS,
            "Plan": PLAN,
            "WrittenAnswer": ANSWER,
            "ModelDraft": MODEL_DRAFT,
            "FactCheck": FACT_CHECK,
            "Advocacy": ADVOCACY,
            "Updates": UPDATES,
            **(outputs or {}),
        }
        self.fail_research_on = fail_research_on
        self.structured_calls: list[dict[str, Any]] = []
        self.research_calls: list[dict[str, Any]] = []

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
        self.structured_calls.append(
            {"output": output.__name__, "tier": tier, "prompt": prompt, "system": system}
        )
        return StructuredResult[T](
            provider=self.name,
            model=MODELS.model_for(tier, self.name, "balanced"),
            output=output.model_validate(self.outputs[output.__name__]),
            usage=Usage(input_tokens=1_000, output_tokens=200),
            latency_ms=5,
        )

    async def research(
        self,
        *,
        system: str,
        prompt: str,
        tier: Tier,
        max_searches: int,
        max_tokens: int = 4096,
    ) -> AsyncIterator[ProviderEvent]:
        self.research_calls.append({"prompt": prompt, "tier": tier, "max_searches": max_searches})
        source = IRS if "credit" in prompt.split("Your sub-question:")[-1] else DOR
        yield SearchStarted(query="search for " + source.title)
        if any(word in prompt.split("Your sub-question:")[-1] for word in self.fail_research_on):
            raise RuntimeError("search backend exploded")
        yield SearchResults(query="search for " + source.title, results=[source])
        yield ResearchDone(
            result=ResearchResult(
                provider=self.name,
                model=MODELS.model_for(tier, self.name, "balanced"),
                segments=[
                    AnswerSegment(text="Finding: "),
                    AnswerSegment(
                        text="a cited fact.",
                        citations=[
                            Citation(url=source.url, title=source.title, cited_text="quote")
                        ],
                    ),
                ],
                sources=[source],
                usage=Usage(input_tokens=10_000, output_tokens=1_000, web_searches=2),
                stop_reason="end_turn",
                latency_ms=7,
            )
        )
