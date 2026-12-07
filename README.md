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
flowchart LR
    UI["Web app (Next.js)"] -- "POST /runs" --> API["FastAPI"]
    API --> R["Researcher agent"]
    R -- "provider adapter" --> C["Claude + web search"]
    R -- "typed events" --> S["Run event log"]
    S -- "Server-Sent Events (live + replay)" --> UI
```

- Every step (search started, results, answer text, cost) is a typed event, streamed live and kept so a run can be replayed.
- Agents ask for a model tier, never a model name; `backend/config/models.yaml` decides which model that is.
- Citations come from Claude's server-side web search. Real API responses are recorded as fixtures so parsing is tested for free.

## License

MIT
