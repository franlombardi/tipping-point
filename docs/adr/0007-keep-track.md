# ADR 0007: Keep track: saved decisions, scheduled re-checks and alerts

- Status: accepted
- Date: 7 Dec 2026

## Context

A decision made today rests on today's figures: a lease offer, a loan rate, a price. Those change. Keep track mode saves a decision, re-checks the figures that matter on a schedule, and tells you when the answer changes.

The easy version would be to re-run the whole question every week. That costs a full run (about $0.30) each time, and it compares two different models of the decision, so "the answer changed" might only mean the modeler built the model differently. The design below re-checks only the facts, keeps everything else fixed, and lets code decide whether the change matters.

## Decision

### 1. What is watched: at most 3 sourced inputs, the ones that move the answer most

- When a decision is saved, code picks the inputs to watch. An input qualifies only if it was **researched and has a source** (confidence verified, likely or uncertain, and at least one source number).
- They are ordered by the engine's sensitivity analysis (how far the margin swings across the input's range), and the top 3 are kept.
- **Updated in phase 7:** inputs the template marks as market figures (rates, prices, lease offers) are watched even without a source; see [ADR 0008](0008-share-export.md).
- **Found in the live test:** the first version counted every "uncertain" input as researched and chose "Years you'll drive this car" as the top input to watch. That is your own plan, not a fact on the web. Unsourced inputs are guesses or your answers, so they are no longer watched. A test covers it.
- Questions asked in Keep track mode run the normal Decide pipeline and are then saved. Any finished decision can also be saved later with "Keep track of this decision". Health and legal questions get no decision model ("inform, don't decide"), so there is nothing to watch.

### 2. The re-check pipeline: research only what is watched

```
one researcher per watched input (fast tier, at most 2 searches each)
  -> updater agent (balanced): today's value for each input, with source numbers
  -> code applies only updates that name a real source, to a watched input
  -> fact-checker on the changed inputs only
  -> code reverts any value the fact-checker marks "uncertain"
  -> decision engine recomputes
  -> code compares old and new, and decides whether to alert
```

- Everything except the watched inputs stays as it was. The comparison is like for like.
- New sources are numbered after the saved decision's sources, so old citations keep their numbers. Sources nothing refers to any more are dropped.
- A value the fact-checker can't confirm is not applied. The result says so: "Not applied (couldn't confirm): ...".
- One re-check cost **about $0.08** in the live test, a quarter of a full run.
- **Found in the live test:** the first re-check asked "What is the current purchase price for this decision?". The researcher found the real price ($24,995 for the LX), but the updater refused to use it because nothing said which car or trim the figure was for. Now each research question names the decision, its options (which name the car and trim) and what the figure covers ("MSRP of the 2026 Civic Sedan LX, before taxes and fees"). The updater sees the same context, and may use the direct current equivalent (the new model year of the same trim) as long as it says so. A third fix came with it: correcting a value by hand used to replace that description with "Edited by you.", which removed the context. It now keeps it.

### 3. The alert rule is code, not a model

- **Alert if the winner flipped**, or **if the margin moved by at least the threshold**.
- Default threshold: a fifth of the margin, and at least $250 (rounded to $50) for money decisions, or at least 5 points for weighted-criteria decisions. It can be changed per decision.
- The message is assembled by code from the numbers: "The answer changed: Buy now wins by $1,823 (was Lease by $5,453). What moved: Purchase price $40,000 → $24,695." No model writes it, so it can't exaggerate.

### 4. Scheduling and cost limits

- Each saved decision is re-checked every 1, 7 or 30 days (weekly by default). A loop inside the backend checks every 5 minutes for anything due.
- The next check time is set **before** a check runs, so a check that fails does not retry in a loop. A failed check is saved with its error and shown on the timeline.
- Automatic checks stop for the day once they have spent $0.50 (setting `recheck_daily_budget_usd`). "Check now" always runs, because you asked for it.
- A re-check uses the provider and preset of the original run, so the comparison stays like for like.

### 5. What you see

- **A banner** at the top of the page when a saved decision changed, with "Mark as read".
- **A Keep track panel**: each saved decision with its current answer, the inputs being watched and their values, the alert threshold, the schedule (changeable), the next and last check dates, "Check now", Pause, Stop tracking, and a timeline of every past check with its cost.
- **The thinking map** shows a re-check like any run: "Re-check" at the top, the researchers, the Updater ("Reads today's figures"), the fact-checker and the engine, which reports "answer changed" or "same answer".

## Verification

The phase test was run live in the app with Claude:

1. Saved the "lease or buy a Honda Civic" decision (Buy won by $1,823).
2. Made the saved purchase price stale by hand: $40,000 instead of $24,695. The saved answer became "Lease wins by $5,453".
3. Clicked "Check now". The re-check found the real price, put it back, and the engine flipped the answer to Buy. An alert appeared with the message above. Cost $0.08.

## Consequences

- Cheap and comparable: a re-check costs about a quarter of a full run, and only the facts change between checks.
- Explainable: every alert lists exactly which figure moved, from what to what, with its source.
- Limitations, stated honestly:
  - **Checks only run while the backend is running.** There is no separate background service. Telegram alerts and an always-on host come later.
  - **Only watched inputs are re-checked.** A new incentive the original model didn't include won't be found. Starting a fresh run is the way to catch those.
  - **The provider is fixed per saved decision.** If that provider has no credit left, the re-check fails (and says so on the timeline). There is no screen yet to switch it.
  - **Hand corrections exist in the API only** (`PUT /watches/{id}/values`), not on screen yet.
