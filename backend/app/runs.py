"""Runs and their event streams.

Every step of a run is recorded as a typed event and saved to SQLite as it
happens. The UI subscribes over Server-Sent Events; a late subscriber first gets
every event already recorded, so any run, live or finished, can be replayed.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.db import Database, as_utc

EventType = Literal[
    "run.started",
    "agent.started",
    "intake.questions",
    "run.waiting",
    "intake.answered",
    "memory.used",
    "plan.ready",
    "search.started",
    "search.results",
    "cost.updated",
    "agent.finished",
    "agent.failed",
    "facts.checked",
    "decision.ready",
    "advocate.ready",
    "answer.ready",
    "watch.created",
    "recheck.result",
    "run.finished",
    "run.failed",
]

TERMINAL_EVENTS: frozenset[str] = frozenset({"run.finished", "run.failed"})

# How each event changes the run's status (others leave it alone).
STATUS_AFTER: dict[str, str] = {
    "run.waiting": "waiting",
    "intake.answered": "running",
    "run.finished": "finished",
    "run.failed": "failed",
}


class BudgetExceeded(RuntimeError):
    pass


class RunEvent(BaseModel):
    run_id: str
    seq: int
    ts: datetime
    type: EventType
    agent: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class Run:
    def __init__(
        self,
        question: str,
        *,
        run_id: str | None = None,
        db: Database | None = None,
        budget_usd: float = 1.00,
    ) -> None:
        self.id = run_id or uuid.uuid4().hex[:12]
        self.question = question
        self.created_at = datetime.now(UTC)
        self.events: list[RunEvent] = []
        self.total_cost_usd = 0.0
        self.budget_usd = budget_usd
        self._db = db
        self._changed = asyncio.Condition()
        self._answers: asyncio.Future[dict[str, str]] | None = None
        self.remember_answers = True  # False: use the answers for this run only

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
        if self._db is not None:
            self._db.append_event(
                run_id=self.id,
                seq=event.seq,
                ts=event.ts,
                type=type,
                agent=agent,
                data=event.model_dump(mode="json")["data"],
                status=STATUS_AFTER.get(type),
                mode=data.get("mode") if type in ("intake.questions", "run.started") else None,
                total_cost_usd=self.total_cost_usd if type == "cost.updated" else None,
            )
        async with self._changed:
            self.events.append(event)
            self._changed.notify_all()
        return event

    def add_cost(self, usd: float) -> None:
        self.total_cost_usd = round(self.total_cost_usd + usd, 6)

    def check_budget(self) -> None:
        """Stop the run before a new stage if it has already spent its budget."""
        if self.total_cost_usd >= self.budget_usd:
            raise BudgetExceeded(
                f"Run budget of ${self.budget_usd:.2f} reached (spent ${self.total_cost_usd:.4f})"
            )

    # Clarifying questions: the run pauses until the user answers (or skips).

    async def wait_for_answers(self, timeout_s: float) -> dict[str, str] | None:
        self._answers = asyncio.get_running_loop().create_future()
        await self.emit("run.waiting")
        try:
            return await asyncio.wait_for(self._answers, timeout_s)
        except TimeoutError:
            return None
        finally:
            self._answers = None

    def submit_answers(self, answers: dict[str, str], remember: bool = True) -> bool:
        if self._answers is None or self._answers.done():
            return False
        self.remember_answers = remember
        self._answers.set_result(answers)
        return True

    @property
    def waiting(self) -> bool:
        return self._answers is not None and not self._answers.done()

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
    """Live runs in memory, every run (live or past) in SQLite."""

    def __init__(self, db: Database, budget_usd: float = 1.00) -> None:
        self.db = db
        self.budget_usd = budget_usd
        self._live: dict[str, Run] = {}
        self._close_interrupted_runs()

    def _close_interrupted_runs(self) -> None:
        """Runs left unfinished by a server restart can't resume: mark them failed."""
        for run_id in self.db.unfinished_run_ids():
            seq = len(self.db.load_events(run_id))
            self.db.append_event(
                run_id=run_id,
                seq=seq,
                ts=datetime.now(UTC),
                type="run.failed",
                agent=None,
                data={"error": "The server restarted before this run finished."},
                status="failed",
            )

    def create(self, question: str) -> Run:
        run = Run(question, db=self.db, budget_usd=self.budget_usd)
        self.db.insert_run(run.id, question, run.created_at)
        self._live[run.id] = run
        return run

    def get_live(self, run_id: str) -> Run | None:
        return self._live.get(run_id)

    def finish(self, run_id: str) -> None:
        """Drop a finished run from memory; its events stay in SQLite."""
        self._live.pop(run_id, None)

    def stored_events(self, run_id: str) -> list[RunEvent] | None:
        if self.db.get_run(run_id) is None:
            return None
        return [
            RunEvent(
                run_id=row.run_id,
                seq=row.seq,
                ts=as_utc(row.ts),
                type=row.type,  # type: ignore[arg-type]
                agent=row.agent,
                data=json.loads(row.data),
            )
            for row in self.db.load_events(run_id)
        ]
