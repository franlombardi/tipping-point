# ADR 0008: Share a decision as one web page, and what the showcase runs fixed

- Status: accepted
- Date: 7 Dec 2026

## Context

Phase 7 is polish and launch. Its main feature is sharing: a partner should be able to open a decision and move the sliders. The app only runs on the PC, so there is no link to send. Sharing has to mean sending a file, and the plan's test is strict: open the exported page with the app turned off, and the sliders must still work.

The phase also records three showcase runs, one per mode. Running them for real found five problems, described in section 5.

## Decision

### 1. One self-contained HTML file

"Share as a web page" (and `GET /runs/{id}/share`) downloads a single HTML file. Everything is inside it: the styles, the scripts, and the decision as JSON (model, analysis, sources, fact-checks, devil's advocate, written answer). It needs no server, no internet and no install. A typical file is about 50 KB.

### 2. The engine runs in the page, and Python stays the source of truth

The sliders must recompute with no backend. The options were:

| Option | Problem |
|---|---|
| Embed Python itself in the page (Pyodide) | 10+ MB, slow to open, and normally loaded from the internet, which breaks "works with the app off" |
| Precompute answers for each slider position | Breaks as soon as two sliders move |
| **Port the engine to JavaScript and prove it matches** | Two implementations to keep in step |

We chose the port, and made keeping it in step automatic:

- `share/engine.js` is a line-by-line port of `backend/app/engine` (about 300 lines). It even copies Python's rounding (a half goes to the even number), which changes the number of loan months in edge cases.
- `uv run python -m tools.share_fixtures` writes `share/fixtures.json`: 114 cases across all five templates, with the answers the Python engine computed. They include defaults, random slider positions and edge cases (half years, paying cash, zero interest).
- **A backend test fails if the fixtures are stale** (someone changed a template without regenerating them).
- **A frontend test fails if the JavaScript disagrees** with any case: winner, totals and every line item to the cent, tipping points, and the order of what matters most.

All 114 matched on the first run. "The AI never does the math" still holds: the page runs tested, deterministic code.

### 3. Safety: the page can't load, send or run anything it shouldn't

The decision contains text from web pages (titles, notes, quotes). So:

- The data is embedded as JSON with `<`, `>` and `&` escaped, so nothing in it can close the `<script>` tag early. A test plants `</script><script>alert("x")</script>` in a source title and checks the whole payload comes back intact.
- The page puts every piece of text on screen as text (`textContent`), never as HTML. Only `http(s)` links become clickable.
- A Content-Security-Policy in the page blocks every network request (`default-src 'none'`). "Works offline" is enforced, not just hoped for. Source links still open when you click them.

### 4. What the page shows

The same decision model as the app: the result, both options with their breakdown, tipping points, what matters most, every slider with its confidence label, source and note, a reset button, the devil's advocate, the written answer (labeled as written for the researched values, since it doesn't change with the sliders), and the source list.

### 5. What the showcase runs found and fixed

1. **The decision model appeared two or three times.** In phase 6 the "Keep track" button got the same React key as the decision model next to it. Siblings with the same key make React duplicate elements on updates. Fixed with a distinct key.
2. **Confusing tipping points.** "Lease wins if price is above $28,314 (now $29,890)" is already true, so it read as if nothing would change. Now it says what flips the answer from where the input is now: "Buy wins if purchase price drops below $28,314". Same wording in the app and the share page.
3. **"Watch my refinance opportunity" modeled the wrong thing.** The modeler set the new rate to the user's alert level (6.5%) instead of today's market rate, so nothing in the model was researched and no watch could be saved. In Keep track mode the modeler is now told to model today's situation with today's figures, never a target. A test checks the instruction reaches the modeler only for Keep track questions.
4. **Market figures without a source were never watched.** The researcher found today's Georgia rate in uncited text, so it had no source, and the phase 6 rule (watch only sourced inputs) skipped the most important figure. Templates now mark their **market figures** (rates, prices, lease offers) in code. Keep track watches market figures and sourced inputs, never your own answers or plans.
5. **A memory fact leaked across topics.** A refinance question reused "How do you expect to pay for the Civic? A car loan". Intake's rules now say a fact only applies to the same purchase or loan, and a new intake eval case checks it.

Also: when a re-check can't confirm any new figure, it now says "No confirmed new figures, so the saved answer stands" and lists what it couldn't find, instead of "No change", which overstated what it knew.

## Consequences

- A decision can be sent to anyone, opened anywhere, and explored without the app or an internet connection.
- The engine exists twice, but CI makes drift impossible to miss: change a template and either the fixtures or the JavaScript test fails until both are updated.
- The exported page is a snapshot. It doesn't update when the saved decision is re-checked; export again for the latest figures.
- The showcase runs were worth more than their $1.30: they found five real problems that unit tests and evals had not.
