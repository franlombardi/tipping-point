"""Build decision specs by code: from a template's defaults, then with chosen values.

Used where no modeler agent is involved: the MCP server and the share page's test cases.
"""

from app.engine.spec import DecisionSpec, Variable
from app.engine.templates import TEMPLATES, weighted_defs


class BadInputs(ValueError):
    """Inputs that don't fit the template (unknown template, keys or criteria)."""


def blank_spec(
    template: str,
    options: list[str] | None = None,
    criteria: list[str] | None = None,
    title: str | None = None,
) -> DecisionSpec:
    """A decision with every input at the template's typical value."""
    t = TEMPLATES.get(template)
    if t is None:
        raise BadInputs(f"Unknown template {template!r}. Choose from {sorted(TEMPLATES)}.")
    names = options or list(t.default_options)
    if len(names) != 2:
        raise BadInputs("A decision compares exactly two options.")
    if t.dynamic:
        if not criteria or not 1 <= len(criteria) <= 8:
            raise BadInputs(
                "The weighted template needs 1 to 8 criteria, e.g. ['Price', 'Commute']."
            )
        defs = weighted_defs(criteria, (names[0], names[1]))
    else:
        defs = t.var_defs
    variables = [
        Variable.model_validate({**d.model_dump(), "value": d.default, "confidence": "assumed"})
        for d in defs
    ]
    return DecisionSpec(
        template=template, title=title or t.name, options=names, variables=variables
    )


def with_values(spec: DecisionSpec, values: dict[str, float], strict: bool = False) -> DecisionSpec:
    """A copy with some inputs changed. A value outside an input's range widens the range.

    strict: refuse keys the decision doesn't have, instead of ignoring them.
    """
    if strict:
        unknown = set(values) - {v.key for v in spec.variables}
        if unknown:
            raise BadInputs(
                f"Unknown inputs {sorted(unknown)}. This decision's inputs: "
                f"{[v.key for v in spec.variables]}."
            )
    copy = spec.model_copy(deep=True)
    for v in copy.variables:
        if v.key in values:
            v.value = values[v.key]
            v.min, v.max = min(v.min, v.value), max(v.max, v.value)
    return copy
