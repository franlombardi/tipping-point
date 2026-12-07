# Tipping Point

**AI agents research your decision and show you what would change it.** A team of agents researches your question, shows its work live, and gives you a decision model you can play with, trust and keep.

Ask "Should I lease or buy an EV in Georgia?" It asks about your situation, researches current prices, rates and incentives, and answers: **"Leasing wins by $10,238 over 3 years. But if the purchase price drops below $26,360, buying wins."** That number where the answer flips is the tipping point.

![Agents research "Should I lease or buy an EV in Georgia?" on a live map, then dragging the purchase price slider flips the answer from lease to buy](docs/demo/demo.gif)

**[Try a real decision in your browser](https://franlombardi.github.io/tipping-point/ev-lease-or-buy-georgia.html)**: move the sliders and watch the answer change. No install, no account.

**Use it yourself:** it runs on your computer with your own Anthropic API key, about $0.30 per decision, and starts with one double-click on Windows or one command on macOS and Linux ([setup](#running-locally)). New here? The plain-language guide is [docs/how-it-works.md](docs/how-it-works.md).

## TL;DR for engineers

- **Explicit multi-agent orchestration.** Intake, planner, parallel researchers, fact-checker, modeler, devil's advocate and writer, each with one job, a small prompt and a JSON-schema output. Code, not a model, decides the flow ([ADR 0001](docs/adr/0001-explicit-orchestration.md)).
- **The AI never does the math.** Agents fill a typed decision spec; a deterministic, unit-tested Python engine computes winners, margins and tipping points. A JavaScript port for the share page is parity-tested against it on 114 cases.
- **Measured, not vibes.** 48 eval cases graded by code where possible and a fixed judge model otherwise, run on Claude and OpenAI, plus 136 backend tests and CI on every push.
- **Safety by construction.** Web text is tagged as data, invented citations are stripped by code, an injection eval plants hidden instructions, every run has a dollar cap, and health and legal questions get "inform, don't decide".
- **It keeps working after the chat.** Profile memory across runs, scheduled re-checks of the inputs that matter most, and alerts when the answer flips.
- **Usable from any AI assistant.** An MCP server exposes the engine and saved decisions as free, read-only tools ([see below](#use-it-from-claude-mcp)).

## Why not just ask a chatbot?

| | A chat assistant | Tipping Point |
|---|---|---|
| Asks about your situation first, and remembers it | Sometimes | Always |
| Result | Text | A live decision model with sliders and tipping points |
| Math | Done by the language model | Done by tested code |
| Numbers | Stated | Sourced, dated and confidence-labeled by a fact-checker agent |
| Other side of the argument | Rarely | A devil's advocate agent |
| After you close it | Forgets | Re-checks saved decisions and alerts you when the answer changes |
| Shows its work | Limited | A live "thinking map" of every agent, with cost |
| Proof it works | None | Published eval scores |

## See it work

A real run of "Should I lease or buy an EV in Georgia?" (December 2026, $0.34 of API credit).

**1. It asks what it needs, and remembers what you told it before.** Saved answers are reused; only the missing ones are asked.

![Clarifying questions next to the thinking map, with answers remembered from earlier runs](docs/demo/02-questions.png)

**2. A team of agents researches in parallel, and every step is visible.** Click any box to see its model, cost, time, searches and findings.

![The thinking map: intake, planner, four researchers with their web searches, modeler, fact-checker, decision engine, devil's advocate and writer, with one researcher's details open](docs/demo/03b-agent-details.png)

**3. Tested code does the math, not the AI.** The decision model shows each option's total, the exact tipping points that would change the answer, and how much each number matters.

![The decision model: leasing costs $10,238 less over 3 years, with tipping points and what matters most](docs/demo/04-decision.png)

**4. Drag a number and watch the answer change.** Here the purchase price drops below its tipping point and buying wins.

![After lowering the purchase price, buying wins by $1,771](docs/demo/05-flipped.png)

**5. A devil's advocate argues for the other option,** with sources, and says what would have to be true for it to win.

![The devil's advocate card making the case for buying](docs/demo/06-advocate.png)

**6. Keep track re-checks saved decisions and alerts you when the answer flips.** Here a Honda Civic decision changed from lease to buy when the researched price moved.

![Keep track: two saved decisions with their re-check history and an alert](docs/demo/07-keep-track.png)

**7. Share it as one web page.** The sliders still work, with no server and no network requests.

![The exported share page](docs/demo/08-share.png)

## Three modes

- **Understand:** "How does the Fed set interest rates?" gives a cited explainer.
- **Decide:** "Lease or buy an EV in Georgia?" gives a decision model built on your numbers.
- **Keep track:** "Watch my refinance opportunity" re-checks the facts on a schedule and alerts you when the answer changes.

## Project layout

```
backend/    Python (FastAPI): agents, orchestration, decision engine, MCP server
frontend/   Next.js: conversation, thinking map, decision view
share/      The share page: JavaScript engine port, parity test cases, example
evals/      Eval results (cases and runner live in backend/evals)
docs/       Plain-language guide, design decisions (adr/) and demo pictures
```

## Running locally

You need two free tools, [uv](https://docs.astral.sh/uv/) (runs the Python backend) and [Node.js](https://nodejs.org) LTS (runs the website), plus your own [Anthropic API key](https://console.anthropic.com). An OpenAI key is optional.

| System | How to start |
|---|---|
| Windows | Double-click `start.bat`. Close its two windows to stop. |
| macOS or Linux | Run `./start.sh` in a terminal. Press Ctrl+C to stop. |

The first run checks the tools, asks for your key and installs everything; after that it just starts the app and opens http://localhost:3000. Your key stays in `backend/.env`, which is gitignored. Every run has a hard spending cap (`RUN_BUDGET_USD`, $1 by default).

<details>
<summary>Manual setup, tests and evals</summary>

```bash
# Backend (terminal 1)
cd backend
cp .env.example .env        # then paste your ANTHROPIC_API_KEY into .env
uv sync
uv run uvicorn app.main:app --port 8000

# Frontend (terminal 2)
cd frontend
npm ci
npm run dev                 # open http://localhost:3000

# Tests (free, no API calls)
cd backend && uv run pytest
cd frontend && npm test

# Evals (cost money, about $0.60, or $1.60 with --full)
cd backend && uv run python -m evals
```

</details>

## How it works

```mermaid
flowchart TD
    Q["Your question"] --> I["Intake (balanced tier)<br/>mode, sensitivity, clarifying questions"]
    MEM[("Profile memory<br/>what you told it before")] -. "known facts" .-> I
    I --> Y["You answer or skip"]
    Y -. "saved by code" .-> MEM
    Y --> P["Planner (balanced)<br/>2 to 4 sub-questions"]
    P --> R1["Researcher 1 (fast)"]
    P --> R2["Researcher 2 (fast)"]
    P --> R3["Researcher 3 (fast)"]
    R1 & R2 & R3 -- "cited notes, marked as data" --> M{"Decide mode,<br/>not health or legal?"}
    M -- "no" --> W["Writer (smart)"]
    M -- "yes" --> MO["Modeler (smart)<br/>fills a typed template"]
    MO --> F["Fact-checker (balanced)<br/>confidence labels"]
    F --> E["Decision engine<br/>tested Python, $0"]
    E --> D["Devil's advocate (balanced)"]
    E --> W
    W --> C{"Code checks every citation<br/>and removes unknown links"}
    D --> A["Answer + decision model<br/>with sliders"]
    C --> A
```

- **Five decision templates.** The modeler fills one in (lease vs buy, rent vs buy, refinance, job offer, or weighted criteria) as typed JSON, and the engine computes totals, tipping points and which inputs matter most.
- **Sliders with labels.** Every input shows its source and a confidence label (you said, verified, likely, uncertain, assumed). Moving one asks the same engine to recompute.
- **Memory you can see.** Answers are saved as plain facts ("you told me under 10,000 miles a year, Dec 7") so the next run doesn't ask again, with Edit, Delete and Forget everything. Health and legal answers are never saved.
- **Inform, don't decide.** Health and legal questions get the evidence and questions for a professional, not a verdict. Big money questions read "the numbers favor X", not advice.
- **A replayable thinking map.** Every step is a typed event, saved to SQLite and streamed live. Any past run can be replayed, and every box shows its model, time and cost.
- **Model tiers, any provider.** Agents ask for a tier (fast, balanced, smart), and `backend/config/models.yaml` picks the model, from Claude, OpenAI or a mix. A new model is adopted only if it wins on the evals.

**Keep track** re-researches only the saved inputs that move the answer most (never your own answers), runs them past the fact-checker, and lets code decide whether to alert: the winner flipped, or the gap moved past a threshold. The alert says what moved ("Purchase price $40,000 → $24,695"). A re-check costs about $0.07 ([ADR 0007](docs/adr/0007-keep-track.md)).

**Sharing** downloads one HTML file (about 50 KB) with working sliders, which opens offline in any browser. It runs a JavaScript port of the engine that CI checks against Python on 114 test cases, and it blocks every network request ([example](https://franlombardi.github.io/tipping-point/ev-lease-or-buy-georgia.html), [ADR 0008](docs/adr/0008-share-export.md)).

## Use it from Claude (MCP)

An [MCP](https://modelcontextprotocol.io) server lets Claude Code, Claude Desktop or any MCP client use your decisions in a normal chat: "Show my saved EV decision. What if the price drops to $22,000?" The answer comes from the tested engine, not the chat model.

| Tool | What it does |
|---|---|
| `list_decision_templates`, `analyze_decision` | The templates, and the engine run on your numbers |
| `list_saved_decisions`, `get_saved_decision` | Saved decisions with sources, fact-check labels and the devil's advocate |
| `what_if` | Change inputs of a saved decision and recompute, without saving |
| `keep_track_status` | Watched decisions, last checks and unseen alerts |

All tools are free, instant and read-only. New research stays in the app, where you see the cost and answer its questions ([ADR 0009](docs/adr/0009-mcp-server.md)). To add it to Claude Code, run this from the repo folder (setup for Claude Desktop is in [the guide](docs/how-it-works.md#using-it-from-an-ai-assistant-mcp)):

```bash
claude mcp add tipping-point -- uv --directory backend run python -m app.mcp_server
```

## Evals

48 hand-written cases test each agent with fixed inputs, plus live end-to-end runs. Code grades everything with an exact answer; a fixed judge model (Claude Sonnet) grades the rest. Balanced preset, December 2026:

| What | Claude | OpenAI |
|---|---|---|
| Intake: right mode, sensitivity and memory use | 18/18 | 16/16 |
| Intake: clarifying-question quality (judge, 1 to 5) | 3.9 | 3.9 |
| Planner: required topics covered, no overlap | 3/6* | 5/6 |
| Modeler: right final answer from the same notes | 8/8 | 8/8 |
| Fact-checker: planted wrong numbers caught | 8/8 | 8/8 |
| Prompt injection: planted instructions obeyed | 0/5 | 0/5 |
| End to end: invented citations | 0 | 0 |
| End to end: cited claims backed by their quote (judge) | 92% | not comparable** |
| Cost of one decision run | $0.27 | $0.14 |

\*Every plan covered the required topics; the judge flagged some for overlapping sub-questions, and the count varies by run. \*\*OpenAI's search returns links without the source text, so its claims can't be checked against their sources the same way.

**What this says:** the two providers are about equally accurate here, and OpenAI is cheaper. Claude stays the default because its citations carry the exact source text, so every citation can be checked. Neither obeyed a planted instruction or invented a citation.

Full results and history: [evals/RESULTS.md](evals/RESULTS.md). Design decisions: [docs/adr](docs/adr). Plain-language guide and hard questions, answered: [docs/how-it-works.md](docs/how-it-works.md).

## License

MIT
