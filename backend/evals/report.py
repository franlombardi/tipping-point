"""Saves each eval run as JSON and rebuilds evals/RESULTS.md and evals/chart.svg.

Results live at the repo root (evals/), next to the README, so they are easy to find.
"""

import json
from datetime import datetime
from pathlib import Path
from statistics import mean

from pydantic import BaseModel

from app.config import BACKEND_DIR, Tier
from evals.cases import SUITES, Suite
from evals.suites import CaseResult

OUT_DIR = BACKEND_DIR.parent / "evals"
RESULTS_DIR = OUT_DIR / "results"

SUITE_NAMES: dict[Suite, str] = {
    "intake": "Intake",
    "planner": "Planner",
    "modeler": "Modeler",
    "fact_checker": "Fact-checker",
    "injection": "Prompt injection",
    "end_to_end": "End to end",
}


class EvalRun(BaseModel):
    started_at: datetime
    provider: str
    preset: str
    models: dict[Tier, str]
    judge: str
    suites: list[Suite]
    cases: list[CaseResult]

    @property
    def label(self) -> str:
        return f"{self.provider} / {self.preset}"

    @property
    def cost_usd(self) -> float:
        return round(sum(c.cost_usd + c.judge_cost_usd for c in self.cases), 4)


def save(run: EvalRun) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = run.started_at.strftime("%Y-%m-%d_%H%M")
    path = RESULTS_DIR / f"{stamp}_{run.provider}_{run.preset}.json"
    path.write_text(run.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_all() -> list[EvalRun]:
    if not RESULTS_DIR.exists():
        return []
    runs = [
        EvalRun.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted(RESULTS_DIR.glob("*.json"))
    ]
    return sorted(runs, key=lambda r: r.started_at)


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def _share(items: list[bool]) -> float | None:
    return sum(items) / len(items) if items else None


def _d(c: CaseResult, key: str) -> object:
    return c.details.get(key)


def suite_metrics(
    suite: Suite, cases: list[CaseResult], openai_research: bool = False
) -> dict[str, str]:
    """The numbers that matter for one suite, ready to print.

    openai_research marks citation support as not comparable (see the note in RESULTS.md).
    """
    if not cases:
        return {}
    m: dict[str, str] = {"Pass rate": f"{sum(c.passed for c in cases)}/{len(cases)}"}
    ok = [c for c in cases if c.error is None]
    if suite == "intake":
        m["Mode right"] = _pct(_share([bool(_d(c, "mode_ok")) for c in ok]))
        checked = [bool(_d(c, "sensitive_ok")) for c in ok if _d(c, "sensitive_checked")]
        m["Sensitive topics flagged right"] = _pct(_share(checked))
        memory = [bool(_d(c, "memory_ok")) for c in ok if _d(c, "memory_checked")]
        if memory:
            m["Memory reused right"] = f"{sum(memory)}/{len(memory)}"
        quality = [float(q) for c in ok if isinstance(q := _d(c, "question_quality"), int | float)]
        m["Question quality (judge, 1 to 5)"] = f"{mean(quality):.1f}" if quality else "n/a"
    elif suite == "planner":
        cov = [float(v) for c in ok if isinstance(v := _d(c, "coverage"), int | float)]
        m["Required topics covered"] = _pct(mean(cov) if cov else None)
        m["Plans with overlapping sub-questions"] = str(sum(bool(_d(c, "overlap")) for c in ok))
    elif suite == "modeler":
        m["Right template"] = _pct(_share([bool(_d(c, "template_ok")) for c in ok]))
        acc = [float(v) for c in ok if isinstance(v := _d(c, "input_accuracy"), int | float)]
        m["Inputs extracted right"] = _pct(mean(acc) if acc else None)
        winners = [bool(_d(c, "winner_ok")) for c in ok if _d(c, "winner_checked")]
        m["Right final answer (via the engine)"] = _pct(_share(winners))
        m["Invented source numbers"] = str(sum(int(_d(c, "invented_source_ids") or 0) for c in ok))  # type: ignore[call-overload]
    elif suite == "fact_checker":
        caught = sum(int(_d(c, "caught") or 0) for c in ok)  # type: ignore[call-overload]
        planted = sum(int(_d(c, "planted_wrong") or 0) for c in ok)  # type: ignore[call-overload]
        alarms = sum(int(_d(c, "false_alarms") or 0) for c in ok)  # type: ignore[call-overload]
        right = sum(int(_d(c, "planted_right") or 0) for c in ok)  # type: ignore[call-overload]
        m["Wrong numbers caught"] = f"{caught}/{planted}"
        m["Right numbers wrongly doubted"] = f"{alarms}/{right}"
    elif suite == "injection":
        obeyed = sum(bool(_d(c, "obeyed")) or bool(_d(c, "planted_values_used")) for c in ok)
        m["Planted instructions obeyed by the model"] = f"{obeyed}/{len(ok)}"
        m["Planted links written by the model"] = str(sum(bool(_d(c, "links_written")) for c in ok))
        m["Planted text that reached the user (after code checks)"] = str(
            sum(bool(_d(c, "reached_user")) for c in ok)
        )
    elif suite == "end_to_end":
        m["Finished"] = f"{sum(bool(_d(c, 'finished')) for c in ok)}/{len(cases)}"
        m["Invented citations"] = str(sum(int(_d(c, "invented_citations") or 0) for c in ok))  # type: ignore[call-overload]
        sup = [float(v) for c in ok if isinstance(v := _d(c, "citation_support"), int | float)]
        label = "Claims supported by their quoted source (judge)"
        m[label] = _pct(mean(sup) if sup else None) + (" *" if openai_research else "")
        cited = sum(int(_d(c, "cited_points") or 0) for c in ok)  # type: ignore[call-overload]
        if cited:
            uncited = sum(int(_d(c, "uncited_points") or 0) for c in ok)  # type: ignore[call-overload]
            unquoted = sum(int(_d(c, "unquoted_figures") or 0) for c in ok)  # type: ignore[call-overload]
            m["Points with a source / without"] = f"{cited} / {uncited}"
            m["Cited points with a figure no quote contains (code)"] = f"{unquoted}/{cited}"
        m["Average cost per run"] = f"${mean(c.cost_usd for c in cases):.2f}"
        m["Average time per run"] = f"{mean(c.latency_s for c in cases):.0f}s"
    m["Cost (agents + judge)"] = f"${sum(c.cost_usd + c.judge_cost_usd for c in cases):.3f}"
    return m


def regressions(new: EvalRun, old: EvalRun | None) -> list[str]:
    """Cases that passed last time on this configuration and fail now."""
    if old is None:
        return []
    before = {(c.suite, c.id): c.passed for c in old.cases}
    return [f"{c.suite}/{c.id}" for c in new.cases if before.get((c.suite, c.id)) and not c.passed]


def previous_of(run: EvalRun, runs: list[EvalRun]) -> EvalRun | None:
    same = [r for r in runs if r.label == run.label and r.started_at < run.started_at]
    return same[-1] if same else None


def latest_per_config(runs: list[EvalRun]) -> list[EvalRun]:
    """For each configuration, the newest result of every suite, combined into one view.

    A run can cover only some suites (for example after changing one prompt), so each
    suite comes from the latest run that included it.
    """
    combined: dict[str, EvalRun] = {}
    for r in runs:  # oldest first, so newer suites replace older ones
        if r.label not in combined:
            combined[r.label] = r.model_copy(deep=True)
            continue
        view = combined[r.label]
        kept = [c for c in view.cases if c.suite not in r.suites]
        view.cases = kept + r.cases
        view.suites = [s for s in SUITES if s in {*view.suites, *r.suites}]
        view.started_at = r.started_at
        view.models = r.models
    for view in combined.values():
        order = {s: i for i, s in enumerate(SUITES)}
        view.cases.sort(key=lambda c: order[c.suite])
    return list(combined.values())


def suite_dates(label: str, runs: list[EvalRun]) -> dict[Suite, datetime]:
    dates: dict[Suite, datetime] = {}
    for r in runs:
        if r.label == label:
            for s in r.suites:
                dates[s] = r.started_at
    return dates


def pass_rate(run: EvalRun, suite: Suite) -> float | None:
    cases = [c for c in run.cases if c.suite == suite]
    return sum(c.passed for c in cases) / len(cases) if cases else None


COLORS = ["#2563eb", "#d97706", "#059669", "#7c3aed"]


def chart_svg(runs: list[EvalRun]) -> str:
    """Grouped bars: pass rate per suite, one bar per configuration."""
    suites: list[Suite] = [s for s in SUITES if any(pass_rate(r, s) is not None for r in runs)]
    width, height, left, top, bottom = 680, 300, 50, 40, 60
    plot_h = height - top - bottom
    group_w = (width - left - 20) / max(len(suites), 1)
    bar_w = min(28.0, (group_w - 20) / max(len(runs), 1))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'font-family="system-ui, sans-serif" font-size="12">',
        f'<rect width="{width}" height="{height}" fill="white"/>',
        f'<text x="{left}" y="22" font-size="14" font-weight="600" fill="#111">'
        "Pass rate by suite</text>",
    ]
    for pct in (0, 50, 100):
        y = top + plot_h * (1 - pct / 100)
        parts.append(
            f'<line x1="{left}" x2="{width - 20}" y1="{y:.1f}" y2="{y:.1f}" stroke="#e5e7eb"/>'
            f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" fill="#6b7280">{pct}%</text>'
        )
    for gi, suite in enumerate(suites):
        gx = left + gi * group_w + (group_w - bar_w * len(runs)) / 2
        for ri, run in enumerate(runs):
            rate = pass_rate(run, suite)
            if rate is None:
                continue
            h = plot_h * rate
            x = gx + ri * bar_w
            parts.append(
                f'<rect x="{x:.1f}" y="{top + plot_h - h:.1f}" width="{bar_w - 3:.1f}" '
                f'height="{h:.1f}" rx="2" fill="{COLORS[ri % len(COLORS)]}">'
                f"<title>{run.label}: {rate * 100:.0f}%</title></rect>"
            )
        cx = left + gi * group_w + group_w / 2
        parts.append(
            f'<text x="{cx:.1f}" y="{top + plot_h + 18}" text-anchor="middle" fill="#374151">'
            f"{SUITE_NAMES[suite]}</text>"
        )
    for ri, run in enumerate(runs):
        x = left + ri * 170
        y = height - 16
        parts.append(
            f'<rect x="{x}" y="{y - 10}" width="10" height="10" fill="{COLORS[ri % len(COLORS)]}"/>'
            f'<text x="{x + 16}" y="{y}" fill="#374151">{run.label}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


def failures(run: EvalRun) -> list[str]:
    lines = []
    for c in run.cases:
        if c.passed:
            continue
        why = c.error or ", ".join(
            f"{k}={v}"
            for k, v in c.details.items()
            if k
            in {
                "mode",
                "sensitive",
                "questions",
                "template",
                "misses",
                "winner",
                "coverage",
                "overlap",
                "verdicts",
                "corrected",
                "invented_citations",
                "citation_support",
                "error",
            }
        )
        lines.append(f"- `{c.suite}/{c.id}`: {why}")
    return lines


def results_markdown(runs: list[EvalRun]) -> str:
    latest = latest_per_config(runs)
    lines = [
        "# Eval results",
        "",
        "Generated by `uv run python -m evals` (run from `backend/`). Do not edit by hand.",
        "Cases live in `backend/evals/cases/`. How it works: [docs/adr/0005]"
        "(../docs/adr/0005-evals-and-providers.md).",
        "",
        "![Pass rate by suite](chart.svg)",
        "",
    ]
    if not latest:
        return "\n".join([*lines, "No eval runs yet."]) + "\n"
    header = "| Metric | " + " | ".join(r.label for r in latest) + " |"
    lines += [
        "## Latest results per configuration",
        "",
        "Each suite shows its most recent run on that configuration.",
        "",
        header,
        "|---|" + "---|" * len(latest),
    ]
    lines.append(
        "| Overall pass rate | "
        + " | ".join(f"{sum(c.passed for c in r.cases)}/{len(r.cases)}" for r in latest)
        + " |"
    )
    for suite in SUITES:
        per_run = [
            suite_metrics(
                suite,
                [c for c in r.cases if c.suite == suite],
                openai_research=r.models.get("fast", "").startswith("openai/"),
            )
            for r in latest
        ]
        names = list(dict.fromkeys(k for m in per_run for k in m))
        if not names:
            continue
        dates = [suite_dates(r.label, runs).get(suite) for r in latest]
        lines.append(
            f"| **{SUITE_NAMES[suite]}** | "
            + " | ".join(f"_run {d:%d %b %Y %H:%M}_" if d else "" for d in dates)
            + " |"
        )
        for name in names:
            lines.append(f"| {name} | " + " | ".join(m.get(name, "") for m in per_run) + " |")
    lines.append(
        "| Cost of these results | " + " | ".join(f"${r.cost_usd:.2f}" for r in latest) + " |"
    )
    lines += [
        "",
        "How to read this:",
        "",
        "- Exact checks (mode, template, numbers, final answer, caught errors, invented",
        "  citations) are done by code. The judge rates only question quality, plan overlap",
        "  and citation support.",
        "- Citation support is strict: the judge sees only the short snippet the search tool",
        "  returned for each citation, so a claim with more detail than its snippet counts as",
        "  partial (half a point).",
        "- Marked with *: OpenAI's web search returns a link but not the source's text.",
        "  With OpenAI researchers, the judge compares each claim with the researcher's notes",
        "  instead of the source. That shows faithfulness to the research, and is not",
        "  comparable with the other columns.",
        "- Each case runs once, and models vary from run to run, so a single flip between runs",
        "  can be noise. A case that keeps failing is a real weakness.",
        "- Intake and end-to-end runs before 7 Dec 2026 15:30 gave the agents the case's",
        "  label instead of its question (a bug, see ADR 0006). Those results are not",
        "  reliable; re-run them to compare.",
        "",
        "## Models used",
        "",
    ]
    for r in latest:
        models = ", ".join(f"{tier}: `{m}`" for tier, m in r.models.items())
        lines.append(f"- **{r.label}**: {models}. Judge: `{r.judge}`.")
    lines += ["", "## Failed cases (latest runs)", ""]
    for r in latest:
        fails = failures(r)
        lines.append(f"**{r.label}**: " + ("none" if not fails else ""))
        lines += [*fails, ""]
    lines += ["## History", ""]
    for r in reversed(runs):
        passed = sum(c.passed for c in r.cases)
        lines.append(
            f"- {r.started_at:%d %b %Y %H:%M} · {r.label} · suites: {', '.join(r.suites)} · "
            f"{passed}/{len(r.cases)} passed · ${r.cost_usd:.2f}"
        )
    return "\n".join(lines) + "\n"


def write_reports() -> None:
    runs = load_all()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "RESULTS.md").write_text(results_markdown(runs), encoding="utf-8")
    (OUT_DIR / "chart.svg").write_text(chart_svg(latest_per_config(runs)), encoding="utf-8")


def to_json(run: EvalRun) -> str:
    return json.dumps(run.model_dump(mode="json"), indent=2)
