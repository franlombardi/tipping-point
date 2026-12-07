"""SQLite storage for runs and their events (via SQLModel).

The event log is the source of truth: a run's status, mode and cost are kept on
the run row for quick listing, but everything can be rebuilt from its events.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine
from sqlmodel import Field, Session, SQLModel, create_engine, select


class RunRow(SQLModel, table=True):
    __tablename__ = "runs"  # pyright: ignore[reportAssignmentType]

    id: str = Field(primary_key=True)
    question: str
    created_at: datetime
    status: str = "running"  # running | waiting | finished | failed
    mode: str | None = None
    total_cost_usd: float = 0.0


class ProfileFact(SQLModel, table=True):
    """Something the user told us once, reused in later runs (see ADR 0006).

    Saved from answers to clarifying questions, by code, at no model cost. The same
    key (e.g. annual_miles) overwrites the old answer, so a fact is never stored twice.
    """

    __tablename__ = "profile_facts"  # pyright: ignore[reportAssignmentType]

    id: int | None = Field(default=None, primary_key=True)
    key: str = Field(index=True, unique=True)
    question: str
    answer: str
    source_run_id: str | None = None
    created_at: datetime
    updated_at: datetime


class WatchRow(SQLModel, table=True):
    """A saved decision the agent keeps checking (Keep track mode, see ADR 0007).

    It stores the decision model as it stands now. Each re-check researches only the
    watched inputs, recomputes with the tested engine, and compares the result.
    """

    __tablename__ = "watches"  # pyright: ignore[reportAssignmentType]

    id: int | None = Field(default=None, primary_key=True)
    run_id: str  # the run that built the decision
    question: str
    title: str
    spec: str  # DecisionSpec as JSON, updated after each re-check
    sources: str = "[]"  # SourceRef list as JSON, the latest check's sources
    keys: str = "[]"  # the input keys re-checked each time, as JSON
    winner: str | None = None  # option name, None for a tie
    margin: float = 0.0
    money: bool = True  # margin in dollars (else in score points)
    threshold: float = 0.0  # alert if the margin moves by at least this much
    every_days: int = 7
    active: bool = True
    provider: str
    preset: str
    created_at: datetime
    next_check_at: datetime
    last_checked_at: datetime | None = None


class CheckRow(SQLModel, table=True):
    """One re-check of a watch: what changed, the new answer, and whether it alerted."""

    __tablename__ = "checks"  # pyright: ignore[reportAssignmentType]

    id: int | None = Field(default=None, primary_key=True)
    watch_id: int = Field(foreign_key="watches.id", index=True)
    run_id: str | None = None  # the re-check run, replayable on the map
    checked_at: datetime
    changes: str = "[]"  # list of {key, label, unit, before, after} as JSON
    winner: str | None = None
    margin: float = 0.0
    flipped: bool = False
    alert: bool = False
    message: str = ""
    seen: bool = False
    cost_usd: float = 0.0
    error: str | None = None


class EventRow(SQLModel, table=True):
    __tablename__ = "events"  # pyright: ignore[reportAssignmentType]

    run_id: str = Field(primary_key=True, foreign_key="runs.id")
    seq: int = Field(primary_key=True)
    ts: datetime
    type: str
    agent: str | None = None
    data: str = "{}"  # JSON


def make_engine(path: Path | None) -> Engine:
    """A SQLite engine for a file, or an in-memory database when path is None."""
    if path is None:
        from sqlalchemy.pool import StaticPool

        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    return engine


def as_utc(ts: datetime) -> datetime:
    """SQLite drops time zones; every timestamp we store is UTC."""
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


class Database:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def insert_run(self, run_id: str, question: str, created_at: datetime) -> None:
        with Session(self.engine) as session:
            session.add(RunRow(id=run_id, question=question, created_at=created_at))
            session.commit()

    def append_event(
        self,
        *,
        run_id: str,
        seq: int,
        ts: datetime,
        type: str,
        agent: str | None,
        data: dict[str, object],
        status: str | None = None,
        mode: str | None = None,
        total_cost_usd: float | None = None,
    ) -> None:
        """Store one event and, in the same transaction, any change to the run row."""
        with Session(self.engine) as session:
            session.add(
                EventRow(
                    run_id=run_id, seq=seq, ts=ts, type=type, agent=agent, data=json.dumps(data)
                )
            )
            row = session.get(RunRow, run_id)
            if row is not None:
                if status is not None:
                    row.status = status
                if mode is not None:
                    row.mode = mode
                if total_cost_usd is not None:
                    row.total_cost_usd = total_cost_usd
                session.add(row)
            session.commit()

    def get_run(self, run_id: str) -> RunRow | None:
        with Session(self.engine) as session:
            return session.get(RunRow, run_id)

    def list_runs(self, limit: int = 20) -> list[RunRow]:
        with Session(self.engine) as session:
            query = select(RunRow).order_by(RunRow.created_at.desc()).limit(limit)  # type: ignore[attr-defined]
            return list(session.exec(query))

    def unfinished_run_ids(self) -> list[str]:
        with Session(self.engine) as session:
            query = select(RunRow.id).where(RunRow.status.in_(["running", "waiting"]))  # type: ignore[attr-defined]
            return list(session.exec(query))

    def load_events(self, run_id: str) -> list[EventRow]:
        with Session(self.engine) as session:
            query = select(EventRow).where(EventRow.run_id == run_id).order_by(EventRow.seq)  # type: ignore[arg-type]
            return list(session.exec(query))

    # Profile memory --------------------------------------------------------------

    def list_facts(self, limit: int = 100) -> list[ProfileFact]:
        with Session(self.engine) as session:
            query = select(ProfileFact).order_by(ProfileFact.updated_at.desc()).limit(limit)  # type: ignore[attr-defined]
            return list(session.exec(query))

    def save_fact(
        self, *, key: str, question: str, answer: str, run_id: str | None, now: datetime
    ) -> ProfileFact:
        """Insert a fact, or overwrite the answer if the key is already known."""
        with Session(self.engine) as session:
            row = session.exec(select(ProfileFact).where(ProfileFact.key == key)).first()
            if row is None:
                row = ProfileFact(
                    key=key,
                    question=question,
                    answer=answer,
                    source_run_id=run_id,
                    created_at=now,
                    updated_at=now,
                )
            else:
                row.question, row.answer, row.source_run_id, row.updated_at = (
                    question,
                    answer,
                    run_id,
                    now,
                )
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def update_fact(self, fact_id: int, answer: str, now: datetime) -> ProfileFact | None:
        with Session(self.engine) as session:
            row = session.get(ProfileFact, fact_id)
            if row is None:
                return None
            row.answer, row.updated_at = answer, now
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def delete_fact(self, fact_id: int) -> bool:
        with Session(self.engine) as session:
            row = session.get(ProfileFact, fact_id)
            if row is None:
                return False
            session.delete(row)
            session.commit()
            return True

    def delete_all_facts(self) -> int:
        with Session(self.engine) as session:
            rows = list(session.exec(select(ProfileFact)))
            for row in rows:
                session.delete(row)
            session.commit()
            return len(rows)

    # Keep track ---------------------------------------------------------------------

    def add_watch(self, watch: WatchRow) -> WatchRow:
        with Session(self.engine) as session:
            session.add(watch)
            session.commit()
            session.refresh(watch)
            return watch

    def get_watch(self, watch_id: int) -> WatchRow | None:
        with Session(self.engine) as session:
            return session.get(WatchRow, watch_id)

    def save_watch(self, watch: WatchRow) -> WatchRow:
        with Session(self.engine) as session:
            merged = session.merge(watch)
            session.commit()
            session.refresh(merged)
            return merged

    def list_watches(self) -> list[WatchRow]:
        with Session(self.engine) as session:
            query = select(WatchRow).order_by(WatchRow.created_at.desc())  # type: ignore[attr-defined]
            return list(session.exec(query))

    def watch_for_run(self, run_id: str) -> WatchRow | None:
        with Session(self.engine) as session:
            return session.exec(select(WatchRow).where(WatchRow.run_id == run_id)).first()

    def due_watches(self, now: datetime) -> list[WatchRow]:
        with Session(self.engine) as session:
            query = (
                select(WatchRow)
                .where(WatchRow.active == True)  # noqa: E712
                .where(WatchRow.next_check_at <= now)
                .order_by(WatchRow.next_check_at)  # type: ignore[arg-type]
            )
            return list(session.exec(query))

    def delete_watch(self, watch_id: int) -> bool:
        with Session(self.engine) as session:
            row = session.get(WatchRow, watch_id)
            if row is None:
                return False
            for check in session.exec(select(CheckRow).where(CheckRow.watch_id == watch_id)):
                session.delete(check)
            session.delete(row)
            session.commit()
            return True

    def add_check(self, check: CheckRow) -> CheckRow:
        with Session(self.engine) as session:
            session.add(check)
            session.commit()
            session.refresh(check)
            return check

    def list_checks(self, watch_id: int, limit: int = 20) -> list[CheckRow]:
        with Session(self.engine) as session:
            query = (
                select(CheckRow)
                .where(CheckRow.watch_id == watch_id)
                .order_by(CheckRow.checked_at.desc())  # type: ignore[attr-defined]
                .limit(limit)
            )
            return list(session.exec(query))

    def unseen_alerts(self) -> list[CheckRow]:
        with Session(self.engine) as session:
            query = (
                select(CheckRow)
                .where(CheckRow.alert == True)  # noqa: E712
                .where(CheckRow.seen == False)  # noqa: E712
                .order_by(CheckRow.checked_at.desc())  # type: ignore[attr-defined]
            )
            return list(session.exec(query))

    def mark_alerts_seen(self) -> int:
        rows = self.unseen_alerts()
        with Session(self.engine) as session:
            for row in rows:
                row.seen = True
                session.add(row)
            session.commit()
        return len(rows)

    def spent_on_checks_since(self, since: datetime) -> float:
        with Session(self.engine) as session:
            query = select(CheckRow.cost_usd).where(CheckRow.checked_at >= since)
            return round(sum(session.exec(query)), 6)
