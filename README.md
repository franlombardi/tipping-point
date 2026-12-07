# Decision Agent (working name)

A team of AI agents that researches your question, shows its work live, and gives you a decision you can play with, trust and keep.

> Status: early development. This README grows with each phase.

## Why not just ask a chatbot?

| | A chat assistant | Decision Agent |
|---|---|---|
| Asks about your situation first, and remembers it | Sometimes | Always |
| Result | Text | A live decision model with sliders and tipping points |
| Math | Done by the language model | Done by tested code |
| Numbers | Stated | Sourced, dated and confidence-labeled by a fact-checker agent |
| Other side of the argument | Rarely | A devil's advocate agent |
| After you close it | Forgets | Re-checks saved decisions and alerts you when the answer changes |
| Shows its work | Limited | A live "thinking map" of every agent, with cost |
| Proof it works | None | Published eval scores |

## Three modes

- **Understand:** "How does the Fed set interest rates?" gives a cited explainer.
- **Decide:** "Lease or buy an EV in Georgia?" gives a decision model built on your numbers.
- **Keep track:** "Watch my refinance opportunity" gives a dashboard and alerts.

## Project layout

```
backend/    Python (FastAPI): agents, orchestration, decision engine
frontend/   Next.js: conversation, thinking map, decision view
evals/      Eval dataset, runner and published results
docs/adr/   Design decisions and why they were made
```

## Running locally

You need Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js 24, and an Anthropic API key. An OpenAI key is optional (it enables the OpenAI and mixed choices).

```bash
# 1. Backend (terminal 1)
cd backend
cp .env.example .env        # then paste your ANTHROPIC_API_KEY into .env
uv sync
uv run uvicorn app.main:app --port 8000

# 2. Frontend (terminal 2)
cd frontend
npm install
npm run dev                 # open http://localhost:3000
```

Tests (free, no API calls): `cd backend && uv run pytest` and `cd frontend && npm test`

Evals (cost money, about $0.60, or $1.60 with `--full`): `cd backend && uv run python -m evals`

## How it works (so far)

```mermaid
flowchart TD
    Q["Your question"] --> I["Intake (balanced tier)<br/>mode, sensitivity, clarifying questions"]
    I --> Y["You answer or skip"]
    Y --> P["Planner (balanced)<br/>2 to 4 sub-questions"]
    P --> R1["Researcher 1 (fast)"]
    P --> R2["Researcher 2 (fast)"]
    P --> R3["Researcher 3 (fast)"]
    R1 & R2 & R3 -- "cited notes" --> M{"Decide mode?"}
    M -- "no" --> W["Writer (smart)"]
    M -- "yes" --> MO["Modeler (smart)<br/>fills a typed template"]
    MO --> F["Fact-checker (balanced)<br/>confidence labels"]
    F --> E["Decision engine<br/>tested Python, $0"]
    E --> D["Devil's advocate (balanced)"]
    E --> W
    W --> C{"Code checks every citation"}
    D --> A["Answer + decision model<br/>with sliders"]
    C --> A
```

- **A team, not one chatbot.** Researchers work in parallel on separate sub-questions, using Claude's web search with citations. Each one is told what its teammates cover, so they don't overlap.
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

## Evals

About 40 hand-written cases test each agent with fixed inputs, plus live end-to-end runs. Code grades everything that has an exact answer; a fixed judge model (Claude Sonnet) grades the rest, whichever provider is under test. Balanced preset, December 2026:

| What | Claude | OpenAI | Mixed |
|---|---|---|---|
| Modeler: right final answer from the same notes | 8/8 | 8/8 | 8/8 |
| Fact-checker: planted wrong numbers caught | 8/8 | 8/8 | 8/8 |
| Intake: right mode and sensitivity | 14/14 | 13/14 | 13/14 |
| Planner: required topics covered, no overlap | 5/6 | 5/6 | 5/6 |
| End to end: invented citations | 0 | 0 | not run |
| End to end: cited claims backed by evidence (judge) | 74% | 81%* | not run |
| Cost of one decision run | $0.27 | $0.17 | |

*OpenAI's search returns links without the source's text, so its claims were checked against the researcher's notes, not the source. Not directly comparable.

**What this says:** on these cases the two providers are about equally accurate, and OpenAI is cheaper. Claude stays the default because its citations carry the exact source text, which the fact-checker reads and which makes every citation checkable against its source. A weakness on every provider: clarifying-question quality scores only 2.4 to 2.7 out of 5.

Full results, failed cases and history: [evals/RESULTS.md](evals/RESULTS.md). How the evals work: [ADR 0005](docs/adr/0005-evals-and-providers.md).

Design decisions: [docs/adr](docs/adr).

## License

MIT
