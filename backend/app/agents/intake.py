"""Intake agent: understands what the user needs before any research starts.

It picks the mode (understand, decide, keep track), flags sensitive topics, and
asks a few clarifying questions whose answers would change the result.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.agents.common import SECURITY_RULE, record_call
from app.config import ModelsConfig
from app.providers.base import Provider
from app.runs import Run

AGENT = "intake"

Mode = Literal["understand", "decide", "track"]


class ClarifyingQuestion(BaseModel):
    id: str = Field(description="Short snake_case id, e.g. annual_miles")
    question: str = Field(description="One plain-language question for the user")
    why: str = Field(description="One short sentence: how the answer changes the result")
    options: list[str] = Field(
        description="2 to 5 suggested answers the user can click, or [] for free text"
    )


class IntakeResult(BaseModel):
    mode: Mode
    restated_question: str = Field(description="The question rewritten clearly in one sentence")
    sensitive: bool = Field(description="True for health, legal or large-money decisions")
    sensitive_reason: str = Field(description="Why it is sensitive, or empty string")
    questions: list[ClarifyingQuestion] = Field(
        description="0 to 4 questions; empty if the question is already clear"
    )


SYSTEM_PROMPT = f"""You are the intake step of a research and decision assistant.
Read the user's question and decide what they need before any research starts.

Pick the mode from what the user asks for, not from the topic:
- understand: they want to learn how or why something works ("How does...", "What is...").
- decide: they are choosing between options or asking "should I...". A sensitive "should I"
  question is still decide; sensitivity is a separate flag.
- track: they ask for something to be watched over time ("keep an eye on", "watch",
  "track", "tell me when", "alert me"), even on a health or money topic.

Ask 0 to 4 clarifying questions, only ones whose answers would change the research or the
answer (location, budget, timeline, personal situation). Never ask what web research can
answer. Offer clickable options when the answer is a choice. Ask nothing if it is clear.
For understand questions, ask nothing unless the explanation truly depends on the user's own
situation, and then at most one question.

Mark it sensitive for health, legal (including questions about someone's rights), or large
financial decisions; the assistant will then inform rather than decide.

{SECURITY_RULE}"""


async def run_intake(run: Run, *, provider: Provider, models: ModelsConfig) -> IntakeResult:
    await run.emit("agent.started", AGENT, task="Understand the question", tier="balanced")
    result = await provider.structured(
        system=SYSTEM_PROMPT,
        prompt=run.question,
        tier="balanced",
        output=IntakeResult,
        effort="low",
    )
    await record_call(
        run,
        AGENT,
        provider=result.provider,
        model=result.model,
        usage=result.usage,
        latency_ms=result.latency_ms,
        models=models,
    )
    intake = result.output
    intake.questions = intake.questions[:4]
    await run.emit("agent.finished", AGENT, **intake.model_dump())
    return intake
