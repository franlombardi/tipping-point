"""Run the evals.

From backend/:
    uv run python -m evals                      # cheap suites, default provider and preset
    uv run python -m evals --full               # also the live end-to-end runs (costs more)
    uv run python -m evals --provider openai    # another provider
    uv run python -m evals --suites intake --limit 3
    uv run python -m evals --report-only        # just rebuild RESULTS.md from saved runs
"""

import argparse
import asyncio
from datetime import UTC, datetime

from app.config import Tier, get_models_config, get_settings
from app.estimate import routes_for
from app.providers.factory import ProviderUnavailable, make_factory
from evals import report
from evals.cases import FULL_ONLY, SUITES, BaseCase, Suite, load_cases
from evals.estimate import rough_cost
from evals.judge import JUDGE_PRESET, JUDGE_PROVIDER
from evals.suites import CaseResult, Context, run_case


def parse_args() -> argparse.Namespace:
    settings = get_settings()
    p = argparse.ArgumentParser(prog="python -m evals", description="Run the eval suites.")
    p.add_argument("--provider", default=settings.model_provider)
    p.add_argument("--preset", default=settings.model_preset)
    p.add_argument("--suites", default="", help="Comma-separated, e.g. intake,modeler")
    p.add_argument("--full", action="store_true", help="Include live end-to-end runs")
    p.add_argument("--limit", type=int, default=0, help="At most this many cases per suite")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--max-usd", type=float, default=3.0, help="Stop starting cases past this")
    p.add_argument("--dry-run", action="store_true", help="List what would run, spend nothing")
    p.add_argument("--report-only", action="store_true")
    return p.parse_args()


def chosen_suites(args: argparse.Namespace) -> list[Suite]:
    if args.suites:
        wanted = [s.strip() for s in args.suites.split(",") if s.strip()]
        unknown = set(wanted) - set(SUITES)
        if unknown:
            raise SystemExit(f"Unknown suites: {sorted(unknown)}. Choose from {list(SUITES)}")
        return [s for s in SUITES if s in wanted]
    return [s for s in SUITES if args.full or s not in FULL_ONLY]


async def main() -> None:
    args = parse_args()
    if args.report_only:
        report.write_reports()
        print(f"Rebuilt {report.OUT_DIR / 'RESULTS.md'}")
        return

    settings = get_settings()
    models = get_models_config()
    suites = chosen_suites(args)
    plan: dict[Suite, list[BaseCase]] = {s: load_cases(s)[: args.limit or None] for s in suites}
    total = sum(len(c) for c in plan.values())
    estimate = rough_cost(models, args.provider, args.preset, {s: len(c) for s, c in plan.items()})
    print(f"{args.provider} / {args.preset}: {total} cases in {', '.join(suites)}")
    print(f"Rough cost: ${estimate:.2f} (stops starting new cases past ${args.max_usd:.2f})")
    if args.dry_run:
        return

    factory = make_factory(settings, models)
    try:
        provider = factory(args.provider, args.preset)
        judge = factory(JUDGE_PROVIDER, JUDGE_PRESET)
    except ProviderUnavailable as exc:
        raise SystemExit(str(exc)) from exc
    ctx = Context(provider, judge, models, settings)

    spent = 0.0
    gate = asyncio.Semaphore(args.concurrency)
    results: list[CaseResult] = []

    async def one(suite: Suite, case: BaseCase) -> None:
        nonlocal spent
        async with gate:
            if spent >= args.max_usd:
                return
            result = await run_case(ctx, suite, case)
            spent += result.cost_usd + result.judge_cost_usd
            results.append(result)
            mark = "PASS" if result.passed else "FAIL"
            note = f"  ({result.error})" if result.error else ""
            print(
                f"  {mark} {suite}/{result.id}  ${result.cost_usd:.3f}  {result.latency_s}s{note}"
            )

    started = datetime.now(UTC)
    await asyncio.gather(*(one(s, c) for s, cases in plan.items() for c in cases))

    flat = [(s, c.id) for s, cases in plan.items() for c in cases]
    order = {key: i for i, key in enumerate(flat)}
    results.sort(key=lambda r: order[(r.suite, r.id)])
    tiers: list[Tier] = ["fast", "balanced", "smart"]
    routes = routes_for(args.provider, models)
    run = report.EvalRun(
        started_at=started,
        provider=args.provider,
        preset=args.preset,
        models={t: f"{routes[t]}/{models.model_for(t, routes[t], args.preset)}" for t in tiers},
        judge=f"{JUDGE_PROVIDER}/{models.model_for('balanced', JUDGE_PROVIDER, JUDGE_PRESET)}",
        suites=suites,
        cases=results,
    )
    path = report.save(run)
    previous = report.previous_of(run, report.load_all())
    report.write_reports()

    print(f"\nPassed {sum(r.passed for r in results)}/{len(results)}, spent ${run.cost_usd:.3f}")
    for suite in suites:
        metrics = report.suite_metrics(
            suite,
            [r for r in results if r.suite == suite],
            openai_research=routes["fast"] == "openai",
        )
        print(f"{report.SUITE_NAMES[suite]}: " + "; ".join(f"{k} {v}" for k, v in metrics.items()))
    if skipped := total - len(results):
        print(f"Skipped {skipped} cases: budget of ${args.max_usd:.2f} reached")
    regressed = report.regressions(run, previous)
    if regressed:
        print("REGRESSIONS since the last run on this configuration: " + ", ".join(regressed))
    print(f"Saved {path.name}; updated evals/RESULTS.md")


if __name__ == "__main__":
    asyncio.run(main())
