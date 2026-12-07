"""Plain-text description of an analysis, handed to the writer and the devil's advocate.

They explain the engine's numbers; they never compute their own.
"""

from app.engine.spec import Analysis, DecisionSpec, Unit
from app.engine.templates import TEMPLATES


def _money(value: float, digits: int = 0) -> str:
    """Dollars with the minus sign first: -$16,265, not $-16,265."""
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.{digits}f}"


def fmt(value: float, unit: Unit) -> str:
    match unit:
        case "usd":
            return _money(value)
        case "usd_per_month":
            return f"{_money(value)}/month"
        case "usd_per_year":
            return f"{_money(value)}/year"
        case "usd_per_mile":
            return f"{_money(value, 2)}/mile"
        case "percent":
            return f"{value:g}%"
        case "years":
            return f"{value:g} years"
        case "miles_per_year":
            return f"{value:,.0f} miles/year"
        case _:
            return f"{value:g}"


def describe(spec: DecisionSpec, analysis: Analysis) -> str:
    ev = analysis.evaluation
    money = TEMPLATES[spec.template].key != "weighted"
    unit: Unit = "usd" if money else "score"
    name = TEMPLATES[spec.template].name
    lines = [f"Model: {spec.title} ({name}). Metric: {ev.metric}, {ev.better} is better."]
    totals = ", ".join(f"{o.name} = {fmt(o.total, unit)}" for o in ev.options)
    if ev.winner < 0:
        lines.append(f"Result: a tie. {totals}.")
    else:
        lines.append(
            f"Result: {ev.options[ev.winner].name} wins by {fmt(ev.margin, unit)}. {totals}."
        )
    lines.append("Inputs:")
    for v in spec.variables:
        src = f" [{', '.join(f'S{s}' for s in v.source_ids)}]" if v.source_ids else ""
        lines.append(f"- {v.label}: {fmt(v.value, v.unit)} ({v.confidence}){src}")
    if analysis.tipping_points:
        lines.append("Tipping points (one input changed, others fixed):")
        for t in analysis.tipping_points[:5]:
            lines.append(
                f"- {t.label}: {t.winner_above} wins above {fmt(t.value, t.unit)}, "
                f"{t.winner_below} below (now {fmt(t.current, t.unit)})"
            )
    else:
        lines.append("Tipping points: none. The winner holds across every input's range.")
    if analysis.sensitivity:
        lines.append(
            "What moves the result most: " + ", ".join(s.label for s in analysis.sensitivity[:4])
        )
    return "\n".join(lines)
