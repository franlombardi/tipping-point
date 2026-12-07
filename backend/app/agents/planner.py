"""Planner agent: splits the question into sub-questions researched in parallel."""

from pydantic import BaseModel, Field

from app.agents.common import SECURITY_RULE, record_call
from app.config import ModelsConfig
from app.providers.base import Provider
from app.runs import Run

AGENT = "planner"


class SubQuestion(BaseModel):
    id: str = Field(description="r1, r2, r3 ...")
    question: str = Field(description="A focused, searchable research question")
    why: str = Field(description="One short sentence: what this adds to the final answer")


class Plan(BaseModel):
    sub_questions: list[SubQuestion] = Field(description="2 to 4 non-overlapping sub-questions")


SYSTEM_PROMPT = f"""You plan research for a question.
Split it into 2 to 4 focused sub-questions that together cover what is needed for a good
answer. Each one is researched by a separate agent with web search, in parallel, so they
must not overlap: give each sub-question its own topic, and if two would search for the
same facts, merge them. Three distinct sub-questions beat four overlapping ones. Before
answering, check every pair: if both would look up the same figure (a price, a tax, a
payback period), keep that figure in only one of them.
Use the user's own situation (location, numbers, timeline) to make them
specific. Prefer sub-questions with factual, checkable answers (current rules, prices,
rates, official guidance), and include one on risks or the strongest counter-argument
when the user is deciding something.

{SECURITY_RULE}"""


async def run_planner(
    run: Run, *, context: str, max_researchers: int, provider: Provider, models: ModelsConfig
) -> Plan:
    await run.emit("agent.started", AGENT, task="Split the question", tier="balanced")
    result = await provider.structured(
        system=SYSTEM_PROMPT,
        prompt=context,
        tier="balanced",
        output=Plan,
        effort="medium",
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
    plan = result.output
    plan.sub_questions = plan.sub_questions[:max_researchers]
    # Give researchers stable ids no matter what the model wrote.
    for i, sub in enumerate(plan.sub_questions, start=1):
        sub.id = f"r{i}"
    await run.emit("plan.ready", AGENT, sub_questions=[s.model_dump() for s in plan.sub_questions])
    await run.emit("agent.finished", AGENT, count=len(plan.sub_questions))
    return plan
