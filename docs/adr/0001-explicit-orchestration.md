# ADR 0001: Explicit orchestration in our own Python code

**Status:** accepted (6 Dec 2026)

## Context

The agent runs a fixed pipeline: intake, then a planner, parallel researchers, a fact-checker, a modeler, a devil's advocate, and a writer. Every step must stream progress events to the UI and record cost.

Options considered:

1. **Claude Agent SDK:** runs the full Claude Code agent loop (with file, shell and web tools, subagents, hooks and sessions) inside our app.
2. **A general agent framework** (graph or crew style libraries).
3. **Our own orchestration** on top of the official model SDKs (Messages API), using `asyncio` for parallel work.

## Decision

Option 3. Following Anthropic's "Building effective agents" guidance, we use a simple, explicit workflow for the parts that are predictable (intake, plan, check, model, write). We give the model autonomy only where it adds value: each researcher decides what to search and read.

## Why

- **Visibility:** every step is our code, so emitting events for the thinking map and recording cost is straightforward.
- **Explainability:** every line can be explained in an interview. No hidden framework behavior.
- **Fit:** the Agent SDK is excellent for open-ended coding agents. Here it would bring file and shell tools we don't want, and hide the orchestration we want to show.
- **Fewer dependencies** means less to break when libraries change.

## Consequences

- We write and test the orchestration ourselves (retries, timeouts, budget caps).
- If a step later needs open-ended autonomy, we can wrap it with the Agent SDK without changing the rest.
