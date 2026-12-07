# ADR 0004: Decide mode, where the AI never does the math

- Status: accepted
- Date: 6 Dec 2026

## Context

For "should I do A or B" questions, a prose answer isn't enough. People want to see the numbers, change the ones that don't fit their situation, and know what would flip the answer. Language models are good at finding numbers and bad at doing arithmetic reliably, and a confident wrong total is worse than no total.

## Decision

**1. Split the work: agents fill in a typed spec, code computes.** In Decide mode the pipeline becomes:

```
researchers -> modeler -> fact-checker -> decision engine -> devil's advocate + writer (in parallel)
```

- The **modeler** (smart tier) picks one of five templates (lease vs buy, rent vs buy, refinance, job offer, weighted criteria) and fills in its inputs from the research. Each input says where it came from: a source number, something you told us, or an estimate.
- The **decision engine** (`backend/app/engine/`) is plain, unit-tested Python. It computes each option's total with a line-by-line breakdown, and costs $0 and the same answer every time.
- The writer gets the engine's result as text and must agree with it. It explains the numbers, it never recalculates them.

**2. Templates instead of free-form formulas.** Each template is a fixed list of inputs (label, unit, default, range) and one compute function, checked against hand-worked examples in `tests/test_engine.py`. Letting a model write formulas would bring back the very errors we are avoiding. The weighted template covers decisions that don't fit a money formula.

**3. Code checks the modeler's work too** (`build_spec`). Unknown inputs are dropped. Missing inputs get the template's typical value, labeled "assumed". Source numbers the model invented are removed. A value outside the slider range widens the range instead of being clipped.

**4. Confidence labels, decided by rules, not vibes.**
- *You said*: you told us in the clarifying questions.
- *Likely*: backed by a real source number.
- *Verified*: the fact-checker confirmed the source supports the number.
- *Uncertain*: an estimate, or no valid source.
- *Assumed*: a typical value we didn't research.

The **fact-checker** (balanced tier) re-reads each sourced input against the quoted source and returns verified, likely or uncertain. It may correct a number only if it cites a source we actually have. An unbacked correction is ignored.

**5. Tipping points and sensitivity, computed by code.**
- *Tipping points*: for each input, sweep its range in 80 steps, find where the winner changes, then narrow it down with 40 rounds of bisection. Shown as "Leasing wins if the monthly payment is below $348 (now $499)".
- *What matters most*: how much the gap between the options moves when each input goes from its minimum to its maximum, sorted by size.

**6. Sliders backed by `POST /recompute`.** The browser sends the edited spec and gets a fresh analysis back in milliseconds. The engine is the only place the math lives, so the page never re-implements it in JavaScript.

**7. A devil's advocate.** After the engine picks a winner, a separate agent (balanced tier) makes the strongest honest case for the losing option, using only our numbered sources, and says what would have to be true for it to win. It runs alongside the writer, and if it fails the run still finishes.

**8. One set of source numbers everywhere.** Sources are numbered once, after research, and the modeler, fact-checker, advocate and writer all use those same numbers. A `[7]` on a slider and a `[7]` in the answer are the same page.

## Alternatives considered

- **Let the writer do the math in prose.** Cheapest, but unverifiable and not interactive.
- **Code execution tool for the model.** The model could write Python per question, but the formulas would change from run to run and couldn't be tested ahead of time.
- **Solve tipping points algebraically.** Exact, but each template would need its own solver. Grid search plus bisection works for any template and is accurate to well under a cent.

## Consequences

- 60 backend tests, including hand-worked engine cases, with no API calls.
- First live run (EV lease vs buy in Georgia): 154 seconds, $0.30, 28 sources, 0 invented citations. Moving the lease payment slider to $300 flipped the winner, as the tipping point predicted.
- Templates limit what Decide mode can model. A question that fits none of them falls back to the weighted template. New templates are code changes with tests, on purpose.
