"""Runs Keep track re-checks: on demand, and on a schedule while the app is running.

The app runs on your PC, so the schedule only advances while the backend is up. A check
that came due while it was off runs at the next poll after it starts. Automatic checks
stop for the day once they have spent the daily budget; a check you start by hand
always runs (it has its own per-run budget like any run).
"""

import asyncio
import logging
from datetime import UTC, datetime

from app.config import ModelsConfig, Settings
from app.db import CheckRow, WatchRow
from app.providers.base import Provider
from app.providers.factory import ProviderFactory
from app.runs import Run, RunStore
from app.tracking import execute_recheck, recheck_question

logger = logging.getLogger("decision_agent")


class AlreadyChecking(RuntimeError):
    pass


class Tracker:
    def __init__(
        self, store: RunStore, factory: ProviderFactory, models: ModelsConfig, settings: Settings
    ) -> None:
        self.store = store
        self.factory = factory
        self.models = models
        self.settings = settings
        self._inflight: set[int] = set()
        self._tasks: dict[str, asyncio.Task[CheckRow]] = {}  # by run id

    def _provider_for(self, watch: WatchRow) -> Provider:
        return self.factory(
            watch.provider or self.settings.model_provider,
            watch.preset or self.settings.model_preset,
        )

    async def _check(self, watch: WatchRow, run: Run) -> CheckRow:
        assert watch.id is not None
        try:
            return await execute_recheck(
                run,
                watch=watch,
                db=self.store.db,
                provider=self._provider_for(watch),
                models=self.models,
                settings=self.settings,
            )
        finally:
            self._inflight.discard(watch.id)
            self.store.finish(run.id)

    def start_check(self, watch: WatchRow) -> Run:
        """Start a re-check now and return its run (stream it like any run).

        Raises ProviderUnavailable if the watch's provider has no key, and AlreadyChecking
        if this watch is being checked right now."""
        assert watch.id is not None
        if watch.id in self._inflight:
            raise AlreadyChecking("This decision is being re-checked right now.")
        self._provider_for(watch)  # fail fast on a missing key
        self._inflight.add(watch.id)
        run = self.store.create(recheck_question(watch))
        task = asyncio.create_task(self._check(watch, run))
        self._tasks[run.id] = task
        task.add_done_callback(lambda _: self._tasks.pop(run.id, None))
        return run

    async def run_due(self, now: datetime | None = None) -> list[CheckRow]:
        """Check every watch that is due, oldest first, within today's budget."""
        now = now or datetime.now(UTC)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        done: list[CheckRow] = []
        for watch in self.store.db.due_watches(now):
            spent = self.store.db.spent_on_checks_since(midnight)
            if spent >= self.settings.recheck_daily_budget_usd:
                logger.info("Daily re-check budget reached ($%.2f); the rest wait.", spent)
                break
            if watch.id in self._inflight:
                continue
            try:
                run = self.start_check(watch)
            except Exception as exc:  # e.g. the provider's key was removed
                logger.warning("Can't re-check watch %s: %s", watch.id, exc)
                continue
            done.append(await self.wait(run.id))
        return done

    async def wait(self, run_id: str) -> CheckRow:
        """Wait for a re-check started by start_check to finish."""
        return await self._tasks[run_id]

    async def loop(self) -> None:
        while True:
            try:
                await self.run_due()
            except Exception:
                logger.exception("Scheduler pass failed")
            await asyncio.sleep(self.settings.scheduler_poll_s)
