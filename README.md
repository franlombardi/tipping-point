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

Coming in phase 1.

## License

MIT
