# ADR 0005: Evals, a second provider, and how models get chosen

- Status: accepted
- Date: 6 Dec 2026

## Context

So far, "it works" meant "it worked when I tried it". That isn't evidence. For an agent, the honest question is: how often does each step get it right, what does it cost, and does a change make things better or worse? Phase 4 also adds OpenAI as a second provider, which only means something if both can be measured the same way.

## Decision

**1. Evals per agent, plus a few end-to-end runs.** About 40 cases in `backend/evals/cases/`, one YAML file per suite:

| Suite | What it checks | How it's graded | Cost |
|---|---|---|---|
| Intake (14) | right mode, sensitive topics flagged, no needless questions | code, plus a judge rates the questions 1 to 5 | ~$0.01 a case |
| Planner (6) | sub-questions cover what matters and don't overlap | a judge, against a list of required topics | ~$0.01 |
| Modeler (8) | right template, right numbers pulled from fixed notes, right final answer | code: values within 2%, winner from the tested engine | ~$0.04 |
| Fact-checker (8) | planted wrong numbers caught, right numbers left alone, a prompt injection ignored | code | ~$0.01 |
| End to end (3) | finishes, invented citations (target 0), cited quotes support each claim | code, plus a judge on each claim | ~$0.30 |

Testing each agent separately, with fixed inputs, is what makes failures explainable. If the modeler gets the wrong answer from the same notes every time, the bug is in the modeler, not the web. The end-to-end runs catch what only shows up when the pieces meet.

**2. Code grades whatever code can.** Mode, template, numbers, winners, caught errors and invented citations are exact checks. A model judges only what has no exact answer (question quality, plan coverage, whether a quote supports a claim), with a short rubric, and only from text it is given.

**3. One fixed judge.** The judge is always Claude Sonnet 5.5, whichever provider is under test, so a score means the same thing in every column. Judge costs are tracked apart from agent costs.

**4. The cases check themselves.** A free unit test confirms every modeler case's expected winner is what the tested engine gives for its expected inputs, and that it isn't a near tie. Another checks every planted fact uses a real input and a real source. A broken case fails CI before it can mislead an eval.

**5. Results are saved and compared.** Every run is saved as JSON in `evals/results/`, then `evals/RESULTS.md` and `evals/chart.svg` are rebuilt from all saved runs: the latest run per configuration side by side, failed cases with reasons, and history. A case that passed last time on the same configuration and fails now is printed as a regression. Evals cost money, so they run by hand, not in CI. A budget cap stops new cases past `--max-usd`.

**6. OpenAI through the same adapter.** `OpenAIProvider` uses OpenAI's Responses API: `responses.parse` for structured outputs, the built-in `web_search` tool for research, `max_tool_calls` as the search limit. Three translation details:
- OpenAI marks a citation as a range of text holding an inline markdown link. The adapter removes the link and attaches the citation to the sentence before it, so the notes look the same as Claude's and the rest of the app doesn't change.
- OpenAI counts cached tokens inside input tokens. The adapter splits them out, and `models.yaml` can list a provider's own cached-input price.
- The adapter streams search progress to the map as each search finishes.

**7. Presets and mixes in `models.yaml`.** Each provider has the same three presets (balanced, best quality, lowest cost). A *mix* serves each tier from a different provider. The `mixed` choice lets Claude research and write while an OpenAI model fact-checks and argues the other side, so the checking comes from a different model family. The app's settings menu shows each choice with an estimated cost per decision, computed from a measured run and current prices, and disables choices whose API key is missing.

**8. New models come in through evals.** `uv run python -m tools.check_models` lists each provider's models and flags ones newer than ours in the same family, plus any model we use that is deprecated, retiring or gone. It never edits `models.yaml`. A candidate model is tried in a preset, the evals run, and it's adopted only if it wins.

## Alternatives considered

- **Only end-to-end evals.** Closest to real use, but each case costs about $0.30, live web results change from day to day, and a failure doesn't say which agent caused it.
- **A model judging everything.** Easier to write, but judges are noisy and can be fooled. Exact checks are cheaper, repeatable and can't be argued with.
- **An eval framework (promptfoo, Braintrust, LangSmith).** Good tools, but our runner is about 500 lines that we understand completely, and it calls the real agents with their real prompts. A framework is worth it once there are many people or many prompts.
- **LiteLLM or another unified API instead of a second adapter.** Covered in ADR 0002: it would cost us each provider's citations and search tools.

## First comparison (7 Dec 2026, balanced preset)

- Accuracy was a near tie: both providers got 8/8 on the modeler and caught 8/8 planted errors. They were within one case of each other on intake and the planner, which is inside run-to-run noise.
- OpenAI was cheaper per decision run ($0.17 vs $0.27) and about as fast.
- The evals found a measurement flaw. OpenAI doesn't return the source's text for a citation, so the adapter first used the sentence just before each link, often a caveat, and citation support read 49%. Using the whole passage gave 81%. That number checks claims against the researcher's notes, not the source, so the report marks it as not comparable.
- Decision: Claude stays the default. Its citations quote the source, which the fact-checker depends on. OpenAI and the mix remain one click away. The mixed setup's end-to-end cases weren't run yet, to stay within the API credit.

## Consequences

- Prompt and model changes can now be checked, not guessed: run the evals before and after.
- The default eval run (36 cases, no web search) costs about $0.60. The full run adds the end-to-end cases, for about $1.60 in total.
- The cases are small and hand-written. They show where each agent is weak, not how it does on every possible question. More cases get added when a real run shows a new failure.
- OpenAI results need an OpenAI API key in `backend/.env`. Until then, the OpenAI and mixed choices show as unavailable in the app.
