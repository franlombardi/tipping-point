"""Write share/fixtures.json: answers from the Python decision engine for the share page's
JavaScript port (share/engine.js) to match.

Run after changing any template:  uv run python -m tools.share_fixtures
tests/test_share.py fails if the file is out of date, and the frontend tests fail if the
JavaScript engine disagrees with it.
"""

import json
import random
from pathlib import Path
from typing import Any

from app.engine.analysis import analyze
from app.engine.spec import DecisionSpec, Variable
from app.engine.templates import TEMPLATES, weighted_defs

FIXTURES = Path(__file__).resolve().parents[2] / "share" / "fixtures.json"
RANDOM_CASES = 20
SEED = 7
SPEC_ONLY_FOR_PEOPLE = {"help", "note", "source_ids", "confidence"}  # no effect on the math

# Values that test the tricky paths: Python's round-half-to-even, paying cash, short stays.
EDGE_CASES: dict[str, list[dict[str, float]]] = {
    "lease_vs_buy": [
        {"horizon_years": 2.5, "lease_term_years": 2.5},
        {"horizon_years": 3.5, "loan_years": 0},
        {"down_payment": 100000, "annual_miles": 25000},
    ],
    "rent_vs_buy": [{"horizon_years": 0.5}, {"home_appreciation": 0, "mortgage_years": 2.5}],
    "refinance": [{"new_rate": 0, "current_rate": 0}, {"horizon_years": 40}],
    "job_offer": [{"a_cost_of_living": 0, "equity_haircut": 100}],
    "weighted": [{"weight_0": 0, "weight_1": 0, "weight_2": 0}],
}


def base_spec(template: str) -> DecisionSpec:
    t = TEMPLATES[template]
    defs = t.var_defs
    options = list(t.default_options)
    if t.dynamic:
        defs = weighted_defs(["Price", "Commute: daily", "Schools"], ("Option A", "Option B"))
        options = ["Option A", "Option B"]
    variables = [Variable.model_validate({**d.model_dump(), "value": d.default}) for d in defs]
    return DecisionSpec(template=template, title=t.name, options=options, variables=variables)


def with_values(spec: DecisionSpec, values: dict[str, float]) -> DecisionSpec:
    copy = spec.model_copy(deep=True)
    for v in copy.variables:
        if v.key in values:
            v.value = values[v.key]
            v.min, v.max = min(v.min, v.value), max(v.max, v.value)
    return copy


def random_values(spec: DecisionSpec, rng: random.Random) -> dict[str, float]:
    """Move about half the sliders to a random notch, like a person exploring."""
    out: dict[str, float] = {}
    for v in spec.variables:
        if rng.random() < 0.5:
            notches = max(1, round((v.max - v.min) / v.step))
            out[v.key] = round(v.min + rng.randint(0, notches) * v.step, 6)
    return out


def generate() -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    cases: list[dict[str, Any]] = []
    for template in TEMPLATES:
        base = base_spec(template)
        specs = [base]
        specs += [with_values(base, values) for values in EDGE_CASES.get(template, [])]
        specs += [with_values(base, random_values(base, rng)) for _ in range(RANDOM_CASES)]
        for spec in specs:
            slim = spec.model_dump(exclude={"variables": {"__all__": SPEC_ONLY_FOR_PEOPLE}})
            cases.append({"spec": slim, "analysis": analyze(spec).model_dump()})
    return cases


def main() -> None:
    FIXTURES.write_text(json.dumps(generate(), separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Wrote {FIXTURES}")


if __name__ == "__main__":
    main()
