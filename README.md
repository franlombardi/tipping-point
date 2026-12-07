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

You need Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js 24, and an Anthropic API key.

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

Tests (free, no API calls): `cd backend && uv run pytest`

## How it works (so far)

```mermaid
flowchart TD
    Q["Your question"] --> I["Intake (balanced tier)<br/>mode, sensitivity, clarifying questions"]
    I --> Y["You answer or skip"]
    Y --> P["Planner (balanced)<br/>2 to 4 sub-questions"]
    P --> R1["Researcher 1 (fast)"]
    P --> R2["Researcher 2 (fast)"]
    P --> R3["Researcher 3 (fast)"]
    R1 & R2 & R3 -- "cited notes" --> W["Writer (smart)<br/>structured, cited answer"]
    W --> C{"Code checks every citation"}
    C --> A["Answer"]
```

- **A team, not one chatbot.** Researchers work in parallel on separate sub-questions, using Claude's web search with citations. Each one is told what its teammates cover, so they don't overlap.
- **Typed handoffs.** Agents pass work to each other as JSON that must match a schema (structured outputs), never as free text.
- **Citations that code checks.** Every cited source gets a number, and the writer may only use those numbers. Code removes any it invents, so a made-up source can't reach you.
- **The thinking map.** Every step is a typed event, saved to SQLite and streamed live to the browser. The map is drawn from those events, so any past run can be replayed step by step. Click a box to see its searches, findings, model, time and cost.
- **Budget and failure rules.** Each run has a dollar cap. One researcher failing doesn't sink the run. A typical run costs about $0.20.
- **No model names in code.** Agents ask for a tier, and `backend/config/models.yaml` decides which model fills it.

Design decisions: [docs/adr](docs/adr).

## License

MIT
