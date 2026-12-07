"""Runs and their event streams.

Every step of a run is recorded as a typed event. The UI subscribes to a run's
events over Server-Sent Events; a late subscriber first receives every event
already recorded, so a run can always be replayed. Phase 2 moves storage to
SQLite; the interface stays the same.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

EventType = Literal[
    "run.started",
    "agent.started",
    "search.started",
    "search.results",
    "answer.delta",
    "cost.updated",
    "agent.finished",
    "run.finished",
    "run.failed",
]

TERMINAL_EVENTS: frozenset[str] = frozenset({"run.finished", "run.failed"})


class RunEvent(BaseModel):
    run_id: str
    seq: int
    ts: datetime
    type: EventType
    agent: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class Run:
    def __init__(self, question: str) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.question = question
        self.events: list[RunEvent] = []
        self._changed = asyncio.Condition()

    @property
    def done(self) -> bool:
        return bool(self.events) and self.events[-1].type in TERMINAL_EVENTS

    async def emit(self, type: EventType, agent: str | None = None, **data: Any) -> RunEvent:
        event = RunEvent(
            run_id=self.id,
            seq=len(self.events),
            ts=datetime.now(UTC),
            type=type,
            agent=agent,
            data=data,
        )
        async with self._changed:
            self.events.append(event)
            self._changed.notify_all()
        return event

    async def subscribe(self) -> AsyncIterator[RunEvent]:
        """Yield every event, past and future, until the run ends."""
        sent = 0
        while True:
            async with self._changed:
                await self._changed.wait_for(lambda n=sent: len(self.events) > n)
                new = self.events[sent:]
            for event in new:
                yield event
            sent += len(new)
            if new and new[-1].type in TERMINAL_EVENTS:
                return


class RunStore:
    def __init__(self) -> None:
        self._runs: dict[str, Run] = {}

    def create(self, question: str) -> Run:
        run = Run(question)
        self._runs[run.id] = run
        return run

    def get(self, run_id: str) -> Run | None:
        return self._runs.get(run_id)
