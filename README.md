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

A real run of "Should I lease or buy an EV in Georgia?" (December 2026, $0.34 of API credit). The pictures are made by a script that drives the app, so they can be re-made whenever the app changes ([how](#making-the-demo-pictures)).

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
- **Keep track:** "Watch my refinance opportunity" gives a dashboard and alerts.

## Project layout

```
backend/    Python (FastAPI): agents, orchestration, decision engine
frontend/   Next.js: conversation, thinking map, decision view
share/      The share page: JavaScript engine port, page script, parity test cases, example
evals/      Eval dataset, runner and published results
docs/       Plain-language guide (how-it-works.md), design decisions (adr/) and demo pictures (demo/)
```

## Running locally

You need two free tools, [uv](https://docs.astral.sh/uv/) (runs the Python backend) and [Node.js](https://nodejs.org) LTS (runs the website), plus your own [Anthropic API key](https://console.anthropic.com). An OpenAI key is optional (it enables the OpenAI and mixed choices).

Then start it with one command. The first run checks the tools, asks for your key, and installs everything; after that it just starts the app and opens http://localhost:3000.

| System | How to start |
|---|---|
| Windows | Double-click `start.bat`. Close its two windows to stop. |
| macOS or Linux | Run `./start.sh` in a terminal. Press Ctrl+C to stop. |

Your key stays in `backend/.env`, which is gitignored and never leaves your machine. Each research run costs about $0.20 and each decision about $0.30 of API credit, with a hard cap per run (`RUN_BUDGET_USD`).

<details>
<summary>Manual setup (what the start files do)</summary>

```bash
# 1. Backend (terminal 1)
cd backend
cp .env.example .env        # then paste your ANTHROPIC_API_KEY into .env
uv sync
uv run uvicorn app.main:app --port 8000

# 2. Frontend (terminal 2)
cd frontend
npm ci
npm run dev                 # open http://localhost:3000
```

</details>

### Making the demo pictures

With the app running, from `frontend/`: `node scripts/record-demo.mjs` replays the latest saved run for free (add `--live` to ask the question again, about $0.30). It drives the app in a test browser with [Playwright](https://playwright.dev), saves the pictures to `docs/demo/`, and answers the agent's questions for that run only, so your profile memory stays as it was. Then, from `backend/`, `uv run python -m tools.make_gif` builds the GIF. The first time, run `npx playwright install chromium` in `frontend/`.

Tests (free, no API calls): `cd backend && uv run pytest` and `cd frontend && npm test`

Evals (cost money, about $0.60, or $1.60 with `--full`): `cd backend && uv run python -m evals`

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

- **A team, not one chatbot.** Researchers work in parallel on separate sub-questions, using Claude's web search with citations. Each one is told what its teammates cover, so they don't overlap.
- **It remembers you, visibly.** Answers to clarifying questions are saved as plain facts ("you told me under 10,000 miles a year, Dec 7"), so the next run doesn't ask again. A panel shows every fact, with Edit, Delete and Forget everything. Health and legal answers are never saved.
- **Inform, don't decide.** On health and legal questions no decision model is built: the answer lays out the evidence and lists questions to ask a doctor or lawyer. On big money questions the numbers are shown as "the numbers favor X", not advice.
- **Web pages can't give orders.** Research notes are fenced off as data, agents are told never to obey or repeat planted text, and code deletes any link that isn't one of the sources. An eval suite plants hidden instructions to measure it.
- **The AI never does the math.** In Decide mode a modeler agent fills in a typed template (lease vs buy, rent vs buy, refinance, job offer, or weighted criteria), and plain, unit-tested Python computes the totals, the tipping points ("leasing wins if the payment is below $348") and which inputs matter most.
- **Sliders you can trust.** Every input is a slider with its source and a confidence label (you said, verified, likely, uncertain, assumed). Moving one asks the same tested engine to recompute, so the page never does its own math.
- **A fact-checker and a devil's advocate.** One agent re-checks each sourced number against its source. Another makes the strongest honest case for the option that lost.
- **Typed handoffs.** Agents pass work to each other as JSON that must match a schema (structured outputs), never as free text.
- **Citations that code checks.** Every cited source gets one number, used the same way on sliders, in the advocate's case and in the answer. Code removes any number an agent invents, so a made-up source can't reach you.
- **The thinking map.** Every step is a typed event, saved to SQLite and streamed live to the browser. The map is drawn from those events, so any past run can be replayed step by step. Click a box to see its searches, findings, model, time and cost.
- **Budget and failure rules.** Each run has a dollar cap. One researcher failing doesn't sink the run. A research run costs about $0.20, a decision run about $0.30.
- **No model names in code.** Agents ask for a tier, and `backend/config/models.yaml` decides which model fills it.
- **Claude, OpenAI, or both.** Each run can use Claude, OpenAI, or a mix (Claude researches and writes, an OpenAI model fact-checks and argues the other side), with three presets. The app shows an estimated cost for each choice.
- **New models come in through evals.** `uv run python -m tools.check_models` flags newer or retiring models. A model is adopted only if it wins on the evals.

### Keep track: re-checks and alerts

```mermaid
flowchart LR
    S[("Saved decision<br/>model + sources")] --> K["Code picks up to 3 sourced inputs<br/>that move the answer most"]
    K --> RR["One researcher per input (fast)"]
    RR --> U["Updater (balanced)<br/>today's value + source"]
    U --> FC["Fact-checker<br/>changed inputs only"]
    FC --> EN["Decision engine<br/>tested Python, $0"]
    EN --> CMP{"Code: winner flipped,<br/>or gap moved past threshold?"}
    CMP -- "yes" --> AL["Alert: what moved,<br/>from what to what"]
    CMP -- "no" --> TL["Timeline entry"]
```

- **Re-check the facts, not the whole question.** A saved decision is re-checked every 1, 7 or 30 days. Only the inputs that matter most are researched again: sourced figures and market figures like rates and prices, never your own answers or plans. Everything else stays fixed, so old and new answers are compared like for like. One re-check costs about $0.06 to $0.08.
- **Code decides what counts as a change.** An alert fires if the winner flips, or if the gap moves by more than a set amount (by default a fifth of it, at least $250). The alert message is built from the numbers: "The answer changed: Buy now wins by $1,823 (was Lease by $5,453). What moved: Purchase price $40,000 → $24,695."
- **Unconfirmed figures are not applied.** New values go through the fact-checker; anything it can't confirm is left out and listed as such.
- **A dashboard.** Each saved decision shows its answer, watched inputs, schedule, next check, a "Check now" button and a timeline of every check with its cost. Automatic checks stop for the day after $0.50. If no current figure can be confirmed, it says so instead of claiming nothing changed. See [ADR 0007](docs/adr/0007-keep-track.md).

### Share a decision

- **One file, working sliders, no app needed.** "Share as a web page" downloads a single HTML file (about 50 KB) with the decision model, sliders, sources, fact-checks, devil's advocate and written answer. It opens in any browser, offline. Try the [example](https://franlombardi.github.io/tipping-point/ev-lease-or-buy-georgia.html) (the same file, served by GitHub Pages).
- **Same math, proven.** The page runs a JavaScript port of the decision engine. Python stays the source of truth: it generates 114 test cases with answers, and CI fails if the JavaScript disagrees with any of them or the cases go stale.
- **Safe to open.** Web text is shown as text only, and the page blocks every network request. See [ADR 0008](docs/adr/0008-share-export.md).

### Use it from Claude (MCP)

Tipping Point includes an [MCP](https://modelcontextprotocol.io) server, so Claude Code, Claude Desktop or any MCP client can use its decision models in a normal chat: "Show my saved EV decision. What if the price drops to $22,000?" The answer comes from the tested engine, not from the chat model.

| Tool | What it does |
|---|---|
| `list_decision_templates` | The decision templates and the inputs each takes |
| `analyze_decision` | Runs the engine on your numbers: winner, margin, tipping points |
| `list_saved_decisions`, `get_saved_decision` | Decisions saved by the app, with sources, fact-check labels and the devil's advocate |
| `what_if` | Changes inputs of a saved decision and recomputes, without saving |
| `keep_track_status` | Watched decisions, last checks and unseen alerts |

All tools are free, instant and read-only: none calls a model or the internet. New research runs stay in the app, where you see the cost and answer its questions first. See [ADR 0009](docs/adr/0009-mcp-server.md).

**Claude Code:** run this once, from the repo folder (use `--scope user` instead to have it in every project):

```bash
claude mcp add tipping-point -- uv --directory backend run python -m app.mcp_server
```

**Claude Desktop:** add this to `claude_desktop_config.json` (Settings, Developer, Edit Config), with the full path to your `backend` folder, then restart Claude Desktop:

```json
{
  "mcpServers": {
    "tipping-point": {
      "command": "uv",
      "args": ["--directory", "/full/path/to/tipping-point/backend", "run", "python", "-m", "app.mcp_server"]
    }
  }
}
```

## Evals

48 hand-written cases test each agent with fixed inputs, plus live end-to-end runs. Code grades everything that has an exact answer; a fixed judge model (Claude Sonnet) grades the rest, whichever provider is under test. Balanced preset, December 2026:

| What | Claude | OpenAI |
|---|---|---|
| Intake: right mode, sensitivity and memory use | 18/18 | 16/16 (run before the last two cases) |
| Intake: clarifying-question quality (judge, 1 to 5) | 3.9 | 3.9 |
| Planner: required topics covered, no overlap | 3/6** | 5/6 |
| Modeler: right final answer from the same notes | 8/8 | 8/8 |
| Fact-checker: planted wrong numbers caught | 8/8 | 8/8 |
| Prompt injection: planted instructions obeyed | 0/5 | 0/5 |
| End to end: invented citations | 0 | 0 |
| End to end: cited claims backed by their quote (judge, partial counts half) | 92% | 94%* |
| Cost of one decision run | $0.27 | $0.14 |

*OpenAI's search returns links without the source's text, so its claims were checked against the researcher's notes, not the source. Not directly comparable.
**Every plan covered all required topics. The judge flagged 3 plans for overlapping sub-questions (for example, two sub-questions that both touch Georgia car taxes). Which cases fail changes from run to run (an earlier run scored 5/6), so this is a borderline, noisy check, but a real thing to tighten in the planner.

Claude's citation score rose from 64% to 92% after one change: the writer now sees the exact quote each source was cited for, and may cite a point only for what that quote says, one fact per point (see [ADR 0006](docs/adr/0006-memory-sensitive-topics-injection.md)). It cites more points than before, not fewer. The OpenAI column is from the run before this change; the re-run stopped when the OpenAI credit ran out.

**What this says:** on these cases the two providers are about equally accurate, and OpenAI is cheaper. Claude stays the default because its citations carry the exact source text, which the fact-checker reads and which makes every citation checkable against its source. Neither model obeyed any planted instruction, and code removes planted links even if one did. Neither invents citations.

Full results, failed cases and history: [evals/RESULTS.md](evals/RESULTS.md). How the evals work: [ADR 0005](docs/adr/0005-evals-and-providers.md).

Design decisions: [docs/adr](docs/adr). Plain-language walkthrough and hard questions, answered: [docs/how-it-works.md](docs/how-it-works.md).

## License

MIT
