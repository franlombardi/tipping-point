# ADR 0003: The research team, its handoffs, and the event log

- Status: accepted
- Date: 6 Dec 2026

## Context

Phase 1 had one researcher answering the whole question. Real questions have several parts (rules, prices, risks), and a single agent either goes shallow or runs long. Phase 2 adds a team and a thinking map that shows the team at work, and that map has to replay any past run exactly.

## Decision

**1. A fixed pipeline with one parallel step**, written in plain Python (`backend/app/orchestrator.py`):

```
intake -> (you answer) -> planner -> researchers in parallel -> writer
```

- **Intake** (balanced tier) picks the mode, flags sensitive topics and asks 0 to 4 clarifying questions. The run pauses until you answer or skip, and times out after 15 minutes.
- **Planner** (balanced) splits the question into 2 to 4 non-overlapping sub-questions.
- **Researchers** (fast tier, one per sub-question) run at the same time with `asyncio.gather`. Each gets the full context, its own sub-question, and the list of its teammates' sub-questions, so they don't search for the same thing (we saw this overlap in the first live run, before the fix).
- **Writer** (smart tier) combines the notes into one answer.

The models choose what to search and what to write. The code chooses the order, the parallelism, the budget checks and the failure handling. This is the "workflow" pattern from Anthropic's *Building effective agents*: give agents freedom only where it pays off (the research), and keep the rest predictable.

**2. Structured outputs for every handoff.** Intake, planner and writer reply through `output_config.format` with a JSON schema generated from Pydantic models. The API guarantees the reply matches, so no agent parses another agent's prose.

**3. A citation chain that code checks.** Researchers cite sources through Claude's web search citations. Code numbers every cited source (`[S1]`, `[S2]`...) and the writer may only refer to those numbers. After the writer answers, code removes any number it invented and counts it (`unsupported_citations`). Pages a researcher saw but didn't cite are never offered to the writer.

**4. Failure and cost rules.**
- One researcher failing doesn't sink the run. The run fails only if every researcher fails.
- Before each stage, the run checks its dollar budget (`RUN_BUDGET_USD`, default $1.00) and stops cleanly if it's spent.
- Each researcher has at most 3 searches. A typical run costs about $0.20.

**5. An event log in SQLite is the source of truth.** Every step is a typed event (`agent.started`, `search.results`, `cost.updated`...), written to SQLite when it happens and streamed to the browser over Server-Sent Events. The thinking map is a pure function of those events, so a live run and a replay draw the same map. Replays play back with the original rhythm, three times faster. If the server restarts mid-run, the unfinished run is marked failed on startup, because a half-finished run can't resume.

## Alternatives considered

- **An autonomous lead agent that spawns sub-agents as tools.** More flexible, but less predictable in cost and harder to test and explain. Our questions have a known shape, so a fixed pipeline is the better fit. We can revisit this if evals show the fixed plan missing things.
- **The writer citing URLs directly.** Simpler, but a model can invent a plausible URL. With numbers that code checks, an invented citation can never reach the user.
- **Storing only final results.** Smaller, but replay and the thinking map need every step.

## Consequences

- Every handoff is typed and unit-tested with a scripted provider: 34 backend tests, no API calls.
- **Prompt caching isn't used yet.** Our system prompts are shorter than the minimum cacheable size, so caching would save nothing. It becomes worth it when prompts grow, for example with profile memory in phase 5.
- **Researchers' facts aren't independently re-checked yet.** The fact-checker agent and confidence labels arrive in phase 3.
