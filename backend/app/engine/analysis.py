"""Evaluate a decision spec, find its tipping points, and rank what matters most."""

from collections.abc import Callable

from app.engine.spec import (
    Analysis,
    DecisionSpec,
    Evaluation,
    LineItem,
    OptionResult,
    Sensitivity,
    TippingPoint,
)
from app.engine.templates import TEMPLATES, Template, Values

# A difference smaller than this (in the metric's unit) counts as a tie.
TIE = 1e-6
GRID = 80  # samples across each input's range when looking for tipping points
BISECT_STEPS = 40


class UnknownTemplate(ValueError):
    pass


def template_for(spec: DecisionSpec) -> Template:
    try:
        return TEMPLATES[spec.template]
    except KeyError as exc:
        raise UnknownTemplate(f"Unknown template {spec.template!r}") from exc


def totals(template: Template, values: Values) -> tuple[float, float]:
    a, b = template.compute(values)
    return sum(i.amount for i in a), sum(i.amount for i in b)


def advantage(template: Template, values: Values) -> float:
    """How much better option 0 is than option 1. Positive: option 0 wins."""
    a, b = totals(template, values)
    return b - a if template.better == "lower" else a - b


def evaluate(spec: DecisionSpec) -> Evaluation:
    template = template_for(spec)
    values = spec.values()
    items_a, items_b = template.compute(values)
    if spec.template == "weighted":
        items_a, items_b = _name_criteria(spec, items_a), _name_criteria(spec, items_b)
    options = [
        OptionResult(
            name=name, total=round(sum(i.amount for i in items), 2), breakdown=_rounded(items)
        )
        for name, items in zip(spec.options, (items_a, items_b), strict=True)
    ]
    adv = advantage(template, values)
    winner = -1 if abs(adv) < TIE else (0 if adv > 0 else 1)
    return Evaluation(
        metric=template.metric(values),
        better=template.better,
        options=options,
        winner=winner,
        margin=round(abs(adv), 2),
    )


def tipping_points(spec: DecisionSpec) -> list[TippingPoint]:
    """For each input, the value where the winner flips (nearest to today's value), if any."""
    template = template_for(spec)
    base = spec.values()
    found: list[TippingPoint] = []
    for var in spec.variables:
        if var.max <= var.min:
            continue

        def adv_at(x: float, key: str = var.key) -> float:
            return advantage(template, {**base, key: x})

        # Walk the input's range; a flip is a sign change between two non-tied samples.
        # (Comparing with the last non-tied sample also catches a flip landing exactly on one.)
        crossings: list[float] = []
        last: tuple[float, float] | None = None
        for i in range(GRID + 1):
            x = var.min + (var.max - var.min) * i / GRID
            y = adv_at(x)
            if abs(y) <= TIE:
                continue
            if last is not None and (last[1] > 0) != (y > 0):
                crossings.append(_bisect(adv_at, last[0], x, last[1]))
            last = (x, y)
        if not crossings:
            continue
        x = min(crossings, key=lambda c: abs(c - var.value))
        below = adv_at(max(var.min, x - (var.max - var.min) / GRID / 2))
        found.append(
            TippingPoint(
                key=var.key,
                label=var.label,
                unit=var.unit,
                value=round(x, 4),
                current=var.value,
                winner_below=spec.options[0] if below > 0 else spec.options[1],
                winner_above=spec.options[1] if below > 0 else spec.options[0],
            )
        )
    # Closest flips (relative to each input's range) first: those are the fragile ones.
    by_var = {v.key: v for v in spec.variables}
    found.sort(key=lambda t: abs(t.value - t.current) / (by_var[t.key].max - by_var[t.key].min))
    return found


def sensitivity(spec: DecisionSpec, top: int = 6) -> list[Sensitivity]:
    """Inputs ranked by how much they move the result across their range."""
    template = template_for(spec)
    base = spec.values()
    rows: list[Sensitivity] = []
    for var in spec.variables:
        lo = advantage(template, {**base, var.key: var.min})
        hi = advantage(template, {**base, var.key: var.max})
        swing = abs(hi - lo)
        if swing > TIE:
            rows.append(
                Sensitivity(
                    key=var.key,
                    label=var.label,
                    unit=var.unit,
                    advantage_at_min=round(lo, 2),
                    advantage_at_max=round(hi, 2),
                    swing=round(swing, 2),
                )
            )
    rows.sort(key=lambda r: r.swing, reverse=True)
    return rows[:top]


def analyze(spec: DecisionSpec) -> Analysis:
    return Analysis(
        evaluation=evaluate(spec),
        tipping_points=tipping_points(spec),
        sensitivity=sensitivity(spec),
    )


def _bisect(f: Callable[[float], float], lo: float, hi: float, f_lo: float) -> float:
    for _ in range(BISECT_STEPS):
        mid = (lo + hi) / 2
        f_mid = f(mid)
        if (f_mid > 0) == (f_lo > 0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    return (lo + hi) / 2


def _rounded(items: list[LineItem]) -> list[LineItem]:
    return [LineItem(label=i.label, amount=round(i.amount, 2)) for i in items]


def _name_criteria(spec: DecisionSpec, items: list[LineItem]) -> list[LineItem]:
    """Weighted template: replace 'Criterion 1' with the criterion's name."""
    labels = {v.key: v.label for v in spec.variables}
    named: list[LineItem] = []
    for i, item in enumerate(items):
        label = labels.get(f"a_score_{i}", item.label)
        named.append(LineItem(label=label.split(": ", 1)[-1], amount=item.amount))
    return named
