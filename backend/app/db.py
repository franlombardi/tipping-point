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
