"""Export a decision as one self-contained web page with working sliders.

The app only runs on your PC, so sharing means sending a file. The page carries the decision
(model, sources, fact-checks, devil's advocate, written answer) and a JavaScript port of the
decision engine (share/engine.js), so the sliders keep working with the app turned off.

Safety: the data includes text from web pages. It is embedded as JSON that can't close its
<script> tag, the page puts it on screen as text only, and a Content-Security-Policy blocks
every network request, so the page can't load or send anything.
"""

import html
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from app.runs import RunEvent

SHARE_DIR = Path(__file__).resolve().parents[2] / "share"

CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data:; base-uri 'none'; form-action 'none'"
)


class NotShareable(ValueError):
    """The run has no decision model to share."""


def _last(events: list[RunEvent], kind: str) -> dict[str, Any] | None:
    found = next((e for e in reversed(events) if e.type == kind), None)
    return found.data if found else None


def _date(value: datetime) -> str:
    return f"{value:%b} {value.day}, {value.year}"


def share_payload(events: list[RunEvent], now: datetime) -> dict[str, Any]:
    """Everything the page shows, taken from the run's stored events."""
    decision = _last(events, "decision.ready")
    if decision is None:
        raise NotShareable("Only decisions with a model can be shared")
    started = next((e for e in events if e.type == "run.started"), None)
    answer = _last(events, "answer.ready")
    checks = _last(events, "facts.checked")
    return {
        "question": started.data.get("question", "") if started else "",
        "run_date": _date(started.ts) if started else "",
        "exported_at": _date(now),
        "decision": decision,
        "checks": checks.get("checks", []) if checks else [],
        "advocate": _last(events, "advocate.ready"),
        "answer": answer.get("answer") if answer else None,
    }


def _json_for_script(data: Any) -> str:
    """JSON that is safe inside <script>: no '<', '>' or '&' can end the tag early."""
    text = json.dumps(data, ensure_ascii=False)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _asset(name: str) -> str:
    text = (SHARE_DIR / name).read_text(encoding="utf-8")
    if "</script" in text.lower() or "</style" in text.lower():
        raise ValueError(f"{name} must not contain a closing script or style tag")
    return text


def render_share_page(payload: dict[str, Any]) -> str:
    title = payload["question"] or payload["decision"]["spec"]["title"]
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>{html.escape(title)} · Decision Agent</title>
<style>
{_asset("page.css")}
</style>
</head>
<body>
<main>
<header id="header"></header>
<div id="results"></div>
<div id="sliders"></div>
<div id="extra"></div>
<footer>Made with Decision Agent. A team of AI agents researched this; the math is plain,
tested code that runs in this page. The page makes no network requests: source links open
only when you click them.</footer>
<noscript>This page needs JavaScript for the sliders.</noscript>
</main>
<script type="application/json" id="decision-data">{_json_for_script(payload)}</script>
<script type="module">
{_asset("engine.js")}
{_asset("page.js")}
</script>
</body>
</html>
"""


def share_filename(payload: dict[str, Any]) -> str:
    title = payload["decision"]["spec"]["title"] or "decision"
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "decision"
    return f"decision-{slug}.html"
