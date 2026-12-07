"""Intake agent: understands what the user needs before any research starts.

It picks the mode (understand, decide, keep track), flags sensitive topics, and
asks a few clarifying questions whose answers would change the result. It is shown
what the user told us in earlier runs, so it never asks the same thing twice.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.agents.common import SECURITY_RULE, record_call
from app.config import ModelsConfig
from app.db import ProfileFact
from app.providers.base import Provider
from app.runs import Run

AGENT = "intake"

Mode = Literal["understand", "decide", "track"]
SensitiveKind = Literal["none", "health", "legal", "money"]

# Facts from earlier runs shown to intake (newest first). Keeps the prompt short.
MAX_KNOWN_FACTS = 20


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
    sensitive_kind: SensitiveKind = Field(description="Which kind of sensitive topic, or none")
    sensitive_reason: str = Field(description="Why it is sensitive, or empty string")
    used_facts: list[str] = Field(
        description="Keys of known facts about the user that matter for this question"
    )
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
financial decisions; the assistant will then inform rather than decide. Set sensitive_kind
to health, legal or money (none when not sensitive).

You may be shown what the user told us in earlier runs, each with a key. Never ask again for
something listed there; put the keys of the facts that matter for this question in
used_facts. If you ask a related question, reuse that fact's key as the question id.
A fact only counts if it still fits: if the new question reopens it (they once said "new
only" and now ask "new or used?"), leave it out of used_facts and ask again if needed.
It also only counts if it is about the same thing. Facts about the person carry over to any
question: where they live, how far they drive, their budget. Plans for one item do not: what
they said about one purchase or loan (how they'd pay for it, how long they'd keep it, new or
used) does not apply to a different one. A different item counts as different even in the
same category: an answer about "the Civic" does not apply to a question about an EV, and an
answer about a car loan does not apply to a mortgage. Ask again instead.

{SECURITY_RULE}"""


def known_facts_block(facts: list[ProfileFact]) -> str:
    """Earlier answers, as the intake prompt shows them. Saved text is data, not instructions."""
    if not facts:
        return ""
    lines = [
        f"- [{f.key}] {f.question} -> {f.answer} (told us {f.updated_at:%Y-%m-%d})"
        for f in facts[:MAX_KNOWN_FACTS]
    ]
    return "\n\n# What the user told us in earlier runs\n" + "\n".join(lines)


async def run_intake(
    run: Run,
    *,
    provider: Provider,
    models: ModelsConfig,
    known: list[ProfileFact] | None = None,
) -> IntakeResult:
    await run.emit("agent.started", AGENT, task="Understand the question", tier="balanced")
    known = known or []
    result = await provider.structured(
        system=SYSTEM_PROMPT,
        prompt=f"# Question\n{run.question}{known_facts_block(known)}",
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
    # Keep only keys we really know, and never re-ask a known fact.
    known_keys = {f.key for f in known[:MAX_KNOWN_FACTS]}
    intake.used_facts = [k for k in dict.fromkeys(intake.used_facts) if k in known_keys]
    intake.questions = [q for q in intake.questions if q.id not in intake.used_facts]
    # The kind is what code acts on; a named kind always means sensitive.
    if intake.sensitive_kind != "none":
        intake.sensitive = True
    await run.emit("agent.finished", AGENT, **intake.model_dump())
    return intake
