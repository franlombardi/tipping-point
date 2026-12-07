"""Share export: one self-contained web page with working sliders."""

import json
import re
from datetime import UTC, datetime

import httpx

from app.runs import RunStore
from app.share import render_share_page, share_payload
from tests.fakes import INTAKE_WITH_QUESTIONS, FakeProvider
from tests.test_memory import run_once
from tests.test_tracking import decide_run
from tools.share_fixtures import FIXTURES, generate

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)


def test_share_fixtures_are_up_to_date() -> None:
    """The JavaScript engine is tested against these answers. If a template changes in
    Python, regenerate them (uv run python -m tools.share_fixtures) and port the change."""
    assert json.loads(FIXTURES.read_text(encoding="utf-8")) == generate()


def data_block(page: str) -> object:
    match = re.search(r'id="decision-data">(.*?)</script>', page, re.DOTALL)
    assert match, "data block missing"
    return json.loads(match.group(1))


async def test_share_downloads_a_self_contained_page(
    client: httpx.AsyncClient, store: RunStore
) -> None:
    run_id = await decide_run(store)
    res = await client.get(f"/runs/{run_id}/share")
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/html")
    assert 'attachment; filename="decision-' in res.headers["content-disposition"]
    page = res.text
    assert "default-src 'none'" in page  # no network requests, ever
    assert "export function analyze" in page and "renderAll()" in page  # engine is inlined
    assert "<script src" not in page and "<link" not in page
    data = data_block(page)
    assert isinstance(data, dict)
    assert data["question"] == "Lease or buy an EV in Georgia?"
    assert data["decision"]["spec"]["variables"] and data["advocate"] is not None


async def test_only_decisions_can_be_shared(client: httpx.AsyncClient, store: RunStore) -> None:
    assert (await client.get("/runs/nope/share")).status_code == 404
    understand = {**INTAKE_WITH_QUESTIONS, "mode": "understand", "questions": []}
    await run_once(store, FakeProvider(intake=understand), {})
    run_id = store.db.list_runs(1)[0].id
    assert (await client.get(f"/runs/{run_id}/share")).status_code == 422


async def test_planted_html_in_web_text_cannot_escape_the_data(store: RunStore) -> None:
    run_id = await decide_run(store)
    events = store.stored_events(run_id)
    assert events
    payload = share_payload(events, NOW)
    evil = '</script><script>alert("x")</script><!--'
    payload["decision"]["sources"].append(
        {"id": 99, "url": "javascript:alert(1)", "title": evil, "quotes": [evil]}
    )
    page = render_share_page(payload)
    assert evil not in page
    assert data_block(page) == payload  # the whole payload survives, nothing ends the tag
