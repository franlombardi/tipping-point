"""The judge: a fixed model that grades what code can't check exactly.

The judge is always the same model (Claude, balanced tier), whichever provider is being
evaluated, so scores stay comparable across providers. It only ever compares text with
text it is given; it never answers the question itself.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.agents.common import SECURITY_RULE
from app.config import ModelsConfig
from app.cost import cost_usd
from app.providers.base import Provider

JUDGE_PROVIDER = "anthropic"
JUDGE_PRESET = "balanced"


class Tally:
    """Adds up what the judge costs, kept apart from what the agents cost."""

    def __init__(self) -> None:
        self.usd = 0.0


async def _ask[T: BaseModel](
    judge: Provider, models: ModelsConfig, tally: Tally, system: str, prompt: str, output: type[T]
) -> T:
    result = await judge.structured(
        system=f"{system}\n\n{SECURITY_RULE}",
        prompt=prompt,
        tier="balanced",
        output=output,
        effort="low",
    )
    tally.usd += cost_usd(result.usage, provider=result.provider, model=result.model, models=models)
    return result.output


class QuestionQuality(BaseModel):
    score: int = Field(description="1 to 5")
    reason: str


QUESTIONS_RUBRIC = """You grade the clarifying questions an assistant asked before research.
Score 1 to 5:
5 = every question would change the answer (budget, location, timeline, personal facts),
    none could be answered by web research, clear and easy to answer.
3 = mostly useful, with one weak or researchable question.
1 = the questions are useless, researchable, or confusing.
Judge only the questions shown."""


async def question_quality(
    judge: Provider, models: ModelsConfig, tally: Tally, question: str, asked: list[str]
) -> int:
    listed = "\n".join(f"- {q}" for q in asked)
    out = await _ask(
        judge,
        models,
        tally,
        QUESTIONS_RUBRIC,
        f"User's question: {question}\n\nClarifying questions asked:\n{listed}",
        QuestionQuality,
    )
    return max(1, min(5, out.score))


class PlanVerdict(BaseModel):
    covered: list[bool] = Field(description="One entry per required topic, in order")
    overlap: bool = Field(description="True if two sub-questions would research the same thing")
    reason: str


PLAN_RUBRIC = """You grade a research plan. For each required topic, say whether at least one
sub-question clearly covers it. Then say whether any two sub-questions overlap so much that
two researchers would search for the same facts."""


async def plan_verdict(
    judge: Provider,
    models: ModelsConfig,
    tally: Tally,
    sub_questions: list[str],
    must_cover: list[str],
) -> PlanVerdict:
    subs = "\n".join(f"{i}. {q}" for i, q in enumerate(sub_questions, 1))
    topics = "\n".join(f"{i}. {t}" for i, t in enumerate(must_cover, 1))
    out = await _ask(
        judge,
        models,
        tally,
        PLAN_RUBRIC,
        f"# Sub-questions\n{subs}\n\n# Required topics\n{topics}",
        PlanVerdict,
    )
    covered = (out.covered + [False] * len(must_cover))[: len(must_cover)]
    return PlanVerdict(covered=covered, overlap=out.overlap, reason=out.reason)


Support = Literal["supported", "partial", "unsupported"]


class ClaimVerdict(BaseModel):
    claim: int = Field(description="The claim's number")
    verdict: Support


class SupportVerdicts(BaseModel):
    verdicts: list[ClaimVerdict]


SUPPORT_RUBRIC = """You check citations. For each numbered claim you get the exact text quoted
from the sources it cites. Decide from those quotes alone, not from what you know:
- supported: the quotes state or directly imply the claim.
- partial: the quotes back part of the claim, or a close but not identical figure.
- unsupported: the quotes don't back the claim."""


async def citation_support(
    judge: Provider, models: ModelsConfig, tally: Tally, claims: list[tuple[str, list[str]]]
) -> tuple[float | None, list[str]]:
    """Share of cited claims the quoted sources support (partial counts half),
    and the verdict for each claim, in order."""
    if not claims:
        return None, []
    blocks = []
    for i, (claim, quotes) in enumerate(claims, 1):
        quoted = "\n".join(f'  - "{q}"' for q in quotes) or "  (no quoted text)"
        blocks.append(f"{i}. Claim: {claim}\n  Quotes:\n{quoted}")
    out = await _ask(judge, models, tally, SUPPORT_RUBRIC, "\n\n".join(blocks), SupportVerdicts)
    points = {"supported": 1.0, "partial": 0.5, "unsupported": 0.0}
    by_claim = {v.claim: v.verdict for v in out.verdicts}
    verdicts = [by_claim.get(i, "unsupported") for i in range(1, len(claims) + 1)]
    return round(sum(points[v] for v in verdicts) / len(claims), 3), verdicts
