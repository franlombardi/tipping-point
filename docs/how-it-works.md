# How Tipping Point works, in plain language

This is a walkthrough of every part of the project: what it does, why it is built that way, and what it costs. The last section answers the hard questions people ask about it.

## The idea in one paragraph

You ask a question ("Should I lease or buy an EV in Georgia?"). Instead of one chatbot answering from memory, a small team of AI agents works on it: one asks about your situation, one splits the question into parts, several research the parts on the web at the same time, one turns the findings into a typed decision model, one checks every number against its source, and one argues for the option that lost. Plain, tested code does all the math. You watch the whole thing happen live on a map, and the result is a model you can play with: move a slider and the answer recomputes.

## The three modes

| Mode | Example | What you get |
|---|---|---|
| Understand | "How does the Fed set interest rates?" | A cited explainer, with sections, caveats and sources |
| Decide | "Lease or buy an EV in Georgia?" | A live decision model: totals, sliders, tipping points, confidence labels, devil's advocate |
| Keep track | "Watch my refinance opportunity" | The same model, saved and re-checked on a schedule, with an alert when the answer changes |

## A run, step by step

1. **Intake** (balanced tier). Reads the question and decides the mode, whether the topic is sensitive (health, legal, big money), and asks 2 to 4 clarifying questions. It sees what you told it in earlier runs and doesn't ask again.
2. **You answer or skip.** Your answers are saved as plain facts by code (no AI writes memory), so the next run can reuse them. You can see, edit and delete every fact.
3. **Planner** (balanced). Splits the question into 2 to 4 sub-questions that don't overlap. Each researcher is told what the others cover.
4. **Researchers** (fast tier, in parallel). Each searches the web (at most 3 searches) and returns notes where every claim carries a citation.
5. **Notes are numbered by code.** Every source gets one number ([S1], [S2]...) used everywhere afterwards. The notes are fenced off as data, so instructions hidden in a web page are treated as text, not orders.
6. **Decide and Keep track only:**
   - **Modeler** (smart tier) picks a template (lease vs buy, rent vs buy, refinance, job offer, or weighted criteria) and fills in every input, each with its basis: sourced, you said, or estimate. It never calculates.
   - **Fact-checker** (balanced) checks every sourced number against the exact quote it came from and labels it verified, likely or uncertain. It can correct a number.
   - **Decision engine** (plain Python, $0) computes totals, the winner, tipping points ("buying wins if the lease payment rises above $376") and which inputs matter most.
   - **Devil's advocate** (balanced) makes the strongest honest case for the option that lost.
7. **Writer** (smart tier) writes the final answer. Code then checks it: any citation number that isn't a real source is removed, any link that isn't a source is deleted, and figures that no quote supports are counted.
8. **Keep track only:** code saves the decision as a watch and schedules the first re-check.

Every step above is an **event** (agent started, search done, cost updated, decision ready...). Events are saved in SQLite and streamed to the browser, which draws the thinking map from them. Because a run is just a list of events, any past run can be replayed step by step.

## Why the AI never does the math

Language models are good at reading and judging sources, and unreliable at arithmetic over many steps (loan amortization, compounding, tax). So the line is drawn sharply:

- Agents produce **typed specs** (JSON that must match a schema): which template, which inputs, what values, from which sources.
- **Deterministic Python** computes everything from those inputs. Each template has unit tests.
- Moving a slider calls the same engine, so the page never does its own math.

This also makes the answer **explainable**: every number on screen is either an input with a source and a confidence label, or the output of tested code.

## Models, tiers and providers

- Agents ask for a **tier** (fast, balanced, smart), never a model name. `backend/config/models.yaml` maps tiers to real models, per provider and preset (balanced, best quality, lowest cost).
- All model calls go through **provider adapters** (Claude and OpenAI). Each call records the provider, model, tokens, cost and time, which feeds the live cost meter.
- A run can use Claude, OpenAI, or a mix (Claude researches and writes; an OpenAI model fact-checks and argues the other side).
- **New models come in only through evals.** A script lists newer or retiring models; a model is adopted only if it wins on the evals.

## Safety

- **Sensitive topics.** On health and legal questions no decision model is built ("inform, don't decide"): the answer lays out the evidence and lists questions for a professional. On big money questions the result reads "the numbers favor X", not advice. Health and legal answers are never saved to memory.
- **Prompt injection.** Web text is wrapped in tags the prompts call data, agents are told never to obey or repeat planted text, code removes unknown links, and an eval suite plants hidden instructions in pages to measure all of it.
- **Budgets.** Each run has a dollar cap ($1 by default). Automatic re-checks stop for the day at $0.50.
- **Secrets.** API keys live only in `backend/.env`, which is never committed.

## Keep track: re-checks and alerts

Re-running the whole question every week would cost a full run and compare two different models of the decision. Instead:

1. When a decision is saved, **code picks up to 3 inputs worth re-checking**, ordered by how much they move the answer. Worth re-checking means backed by a source, or marked by the template as a **market figure** (a rate, a price, a lease offer). Your own answers and plans are never re-checked.
2. A re-check sends **one researcher per watched input**, then an **updater** agent reads today's value with its source. Code applies only updates that cite a real source; the fact-checker checks those; anything it doubts is not applied.
3. The engine recomputes, and **code decides** whether to alert: the winner flipped, or the gap moved past a threshold (a fifth of the gap, at least $250). The message is built from the numbers ("What moved: Purchase price $40,000 → $24,695").
4. If no current figure could be confirmed, it says so ("No confirmed new figures, so the saved answer stands"), rather than claiming nothing changed.

One re-check costs about $0.06 to $0.08. See [ADR 0007](adr/0007-keep-track.md).

## Sharing a decision

The app runs on your PC, so sharing means sending a file. "Share as a web page" downloads **one HTML file** with the decision model, sliders, sources, fact-checks, devil's advocate and written answer. It opens in any browser without the app.

For the sliders to work in that file, the engine runs in the page: `share/engine.js` is a line-by-line JavaScript port of the Python engine. To make sure the two never drift apart, Python generates 114 test cases with their answers (`share/fixtures.json`); a backend test fails if those go stale, and a frontend test fails if the JavaScript disagrees with any of them. The page also blocks every network request (Content-Security-Policy) and puts web text on screen as text only. See [ADR 0008](adr/0008-share-export.md) and the [example page](https://franlombardi.github.io/tipping-point/ev-lease-or-buy-georgia.html).

## Using it from an AI assistant (MCP)

MCP (Model Context Protocol) is the standard way to give an AI assistant extra tools. Tipping Point has an MCP server, so you can ask Claude Code or Claude Desktop things like "what if the EV price drops to $22,000?" about a decision you saved, and the answer is computed by the same tested engine the app uses.

It only offers the free parts: looking up saved decisions, running the engine on new numbers, "what if" changes, and Keep track status. Nothing it does costs money, calls a model or changes your data. Starting new research stays in the app, because that costs money and the agents need to ask you questions first. The reasoning is in [ADR 0009](adr/0009-mcp-server.md).

To set it up:

- **Claude Code:** from the repo folder, run `claude mcp add tipping-point -- uv --directory backend run python -m app.mcp_server`. It's added for this project only, so it costs nothing in other projects.
- **Claude Desktop:** open Settings, then Developer, then Edit Config, and add this to `claude_desktop_config.json` (with the full path to your `backend` folder). Then fully quit and reopen Claude Desktop.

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

## Proof: tests and evals

- **Tests** (free, run on every push by GitHub Actions): pytest for the backend with recorded model responses, unit tests on every template, Vitest for the frontend (including the engine parity tests), plus lint and type checks.
- **Evals** (cost money, run by hand): about 50 hand-written cases that test each agent with fixed inputs, plus live end-to-end runs. Code grades exact answers; a fixed judge model grades the rest. Results and history are in [evals/RESULTS.md](../evals/RESULTS.md).

## What it costs

| Run | Typical cost (Claude, balanced) | Time |
|---|---|---|
| Understand | about $0.20 | under a minute |
| Decide | about $0.30 to $0.36 | 1 to 2 minutes |
| Keep track re-check | about $0.06 to $0.08 | under a minute |
| Moving a slider, sharing | $0 | instant |

## Known limitations

- Re-checks run only while the backend is running; there is no always-on host yet.
- A re-check only looks at the watched inputs, so a brand-new incentive the original model didn't include won't be found.
- The planner sometimes writes sub-questions that overlap a little (the eval flags 1 to 3 of 6 plans, varying by run).
- Intake asks what should trigger an alert, but the alert rule is fixed in code; that answer isn't used yet.
- A re-check uses the provider of the original run, with no screen yet to switch it.

## Hard questions, answered

**Why several agents instead of one big prompt?**
Each agent has one job, a small prompt and a typed output, so each can be tested and evaluated on its own, and given the cheapest model that does the job well (researchers use the fast tier, the modeler and writer the smart tier). Parallel researchers also make it faster.

**Why not an agent framework?**
The flow is known in advance, so explicit orchestration in plain Python is simpler to read, test and debug than a framework deciding the next step. See [ADR 0001](adr/0001-explicit-orchestration.md).

**How do you stop the model from making up numbers?**
Three layers: the modeler must give a basis and source for each input; the fact-checker checks sourced numbers against the exact quote; code removes any citation that doesn't exist. And the math itself is never done by a model.

**How do you know it works?**
Evals with known answers for each agent, a judge model for quality, published results with failures listed, and a rule that no change ships if it makes the evals worse.

**What happens when a web page contains instructions?**
The text is fenced off as data, the agents are told not to obey or repeat it, and code deletes links that aren't sources. The injection eval plants five kinds of attack; on the latest runs no planted instruction was obeyed.

**How do you keep the JavaScript engine in the share page correct?**
Python stays the source of truth. It writes test cases with answers; CI fails if they are stale or if the JavaScript disagrees with any of them.

**What would you do next?**
An always-on host so re-checks run without the PC, Telegram alerts, a planner fix for overlapping sub-questions, and a screen to change a saved decision's provider.

**What was the hardest bug?**
Two found only by running it for real. A re-check found the right price but refused to use it, because the research question never named the car or trim. And a "watch my refinance" question modeled the user's target rate instead of today's rate, so there was nothing to re-check. Both are now covered by tests, and the stories are in ADRs 0007 and 0008.
