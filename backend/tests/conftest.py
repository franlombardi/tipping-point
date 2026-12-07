from collections.abc import AsyncIterator, Iterator

import httpx
import pytest

from app.config import Settings
from app.db import Database, make_engine
from app.main import app, get_provider, get_run_store, get_tracker
from app.runs import RunStore
from app.scheduler import Tracker
from tests.fakes import MODELS, FakeProvider


@pytest.fixture
def store() -> RunStore:
    """A run store on a fresh in-memory database."""
    return RunStore(Database(make_engine(None)))


@pytest.fixture
def fake_provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def tracker(store: RunStore, fake_provider: FakeProvider) -> Tracker:
    settings = Settings(anthropic_api_key="", scheduler_enabled=False)
    return Tracker(store, lambda choice, preset: fake_provider, MODELS, settings)


@pytest.fixture(autouse=True)
def override_dependencies(
    store: RunStore, fake_provider: FakeProvider, tracker: Tracker
) -> Iterator[None]:
    """API tests never touch the real database file or the real API."""
    app.dependency_overrides[get_run_store] = lambda: store
    app.dependency_overrides[get_provider] = lambda: lambda choice, preset: fake_provider
    app.dependency_overrides[get_tracker] = lambda: tracker
    yield
    app.dependency_overrides.clear()


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
