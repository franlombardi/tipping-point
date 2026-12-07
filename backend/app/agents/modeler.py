"""Modeler agent: turns the research into the inputs of a decision template.

The modeler only chooses numbers and says where each came from. It never computes the
answer: the decision engine (tested code) does that. Code also validates its output:
unknown inputs are dropped, missing ones get a labeled typical value, out-of-range values
widen the slider, and source numbers that don't exist are removed.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.agents.common import SECURITY_RULE, notes_block, record_call
from app.agents.writer import SourceRef
from app.config import ModelsConfig
from app.engine.spec import DecisionSpec, VarDef, Variable
from app.engine.templates import TEMPLATES, weighted_defs
from app.providers.base import Provider
from app.runs import Run

AGENT = "modeler"

TemplateKey = Literal["lease_vs_buy", "rent_vs_buy", "refinance", "job_offer", "weighted"]


class ModelInput(BaseModel):
    key: str = Field(description="An input key from the chosen template")
    value: float = Field(description="Plain number in the input's unit; percent as 7.5, not 0.075")
    basis: Literal["sourced", "user", "estimate"] = Field(
        description="sourced: from a cited source; user: the user said it; estimate: your judgment"
    )
    source_ids: list[int] = Field(description="[S#] numbers backing a sourced value, else []")
    note: str = Field(description="One short sentence: where the number comes from, with its date")


class Criterion(BaseModel):
    name: str = Field(description="Short name, e.g. 'commute time'")
    weight: float = Field(description="Importance to this user, 0 to 10")
    score_a: float = Field(description="First option's score, 0 to 10")
    score_b: float = Field(description="Second option's score, 0 to 10")
    source_ids: list[int]
    note: str


class ModelDraft(BaseModel):
    template: TemplateKey
    title: str = Field(description="The decision in a few words, e.g. 'Lease or buy an EV'")
    option_a: str = Field(description="Name of the first option, in the template's order")
    option_b: str = Field(description="Name of the second option")
    inputs: list[ModelInput] = Field(
        description="Values for the template's inputs; [] for weighted"
    )
    criteria: list[Criterion] = Field(description="3 to 6 criteria for weighted, else []")


def template_catalog() -> str:
    lines: list[str] = []
    for t in TEMPLATES.values():
        lines.append(
            f"## {t.key}: {t.name} (options: {t.default_options[0]}, {t.default_options[1]})"
        )
        lines.append(t.description)
        for d in t.var_defs:
            lines.append(f"- {d.key} ({d.unit}): {d.label}. Typical {d.default:g}.")
    return "\n".join(lines)


SYSTEM_PROMPT = f"""You build the inputs of a decision model from research notes.

Pick the template that fits the user's decision. Use "weighted" only if no money template fits.
Then give a value for every input of that template:
- Prefer numbers from the research notes, with their [S#] source numbers (basis "sourced").
- Use what the user told us exactly (basis "user").
- If neither covers an input, give a sensible estimate for this user and say so (basis
  "estimate"). Never present an estimate as sourced.
- Values are plain numbers in the input's unit. Percent as 7.5 for 7.5%.
- Keep the template's option order and name the options for this user's situation.

You choose inputs only. Never calculate totals or say which option wins: tested code does that.

{SECURITY_RULE}

# Templates
{template_catalog()}"""


# Found in a live showcase run: asked to "watch my refinance opportunity", the modeler set
# the new rate to the user's alert level (6.5%) instead of today's researched rate, so
# nothing in the model was researched and there was nothing to re-check.
TRACK_NOTE = """# Keep track
This decision will be saved and re-checked on a schedule as figures change. Model the choice
as it stands today, with today's researched figures (for example today's market rate or
price), sourced. Do not use a target or alert level the user mentioned as an input."""


def _variable(d: VarDef, **overrides: object) -> Variable:
    return Variable.model_validate({**d.model_dump(), "value": d.default, **overrides})


def build_spec(draft: ModelDraft, sources: list[SourceRef]) -> tuple[DecisionSpec, list[str]]:
    """Validate the modeler's draft into a spec the engine can run. Returns (spec, warnings)."""
    template = TEMPLATES[draft.template]
    known = {s.id for s in sources}
    warnings: list[str] = []
    options = (
        draft.option_a or template.default_options[0],
        draft.option_b or template.default_options[1],
    )

    if template.dynamic:
        criteria = draft.criteria[:6]
        defs = weighted_defs([c.name for c in criteria], options)
        variables: list[Variable] = []
        for i, c in enumerate(criteria):
            ids = [s for s in c.source_ids if s in known]
            confidence = "likely" if ids else "uncertain"
            for d, value in zip(
                defs[3 * i : 3 * i + 3], (c.weight, c.score_a, c.score_b), strict=True
            ):
                variables.append(
                    _variable(
                        d,
                        value=min(max(value, d.min), d.max),
                        source_ids=ids if d.key != f"weight_{i}" else [],
                        confidence=confidence if d.key != f"weight_{i}" else "assumed",
                        note=c.note,
                    )
                )
        return DecisionSpec(
            template=template.key, title=draft.title, options=list(options), variables=variables
        ), warnings

    given = {i.key: i for i in draft.inputs}
    for key in given.keys() - {d.key for d in template.var_defs}:
        warnings.append(f"Ignored unknown input {key!r}")

    variables = []
    for d in template.var_defs:
        item = given.get(d.key)
        if item is None:
            variables.append(
                _variable(
                    d,
                    confidence="assumed",
                    note="Typical value, not researched. Adjust it to your situation.",
                )
            )
            continue
        ids = [s for s in item.source_ids if s in known]
        if len(ids) < len(item.source_ids):
            warnings.append(f"Removed invented source numbers from {d.key}")
        if item.basis == "user":
            confidence = "user"
        elif item.basis == "sourced" and ids:
            confidence = "likely"  # until the fact-checker looks at it
        else:
            confidence = "uncertain"
        # A real value outside the usual range widens the slider instead of being clipped.
        lo, hi = min(d.min, item.value), max(d.max, item.value)
        variables.append(
            _variable(
                d,
                value=item.value,
                min=lo,
                max=hi,
                source_ids=ids,
                confidence=confidence,
                note=item.note,
            )
        )
    return DecisionSpec(
        template=template.key, title=draft.title, options=list(options), variables=variables
    ), warnings


async def run_modeler(
    run: Run,
    *,
    context: str,
    notes: str,
    sources: list[SourceRef],
    provider: Provider,
    models: ModelsConfig,
    track: bool = False,
) -> DecisionSpec:
    await run.emit("agent.started", AGENT, task="Build the decision model", tier="smart")
    track_note = f"\n\n{TRACK_NOTE}" if track else ""
    result = await provider.structured(
        system=SYSTEM_PROMPT,
        prompt=f"{context}{track_note}\n\n# Research notes\n{notes_block(notes)}",
        tier="smart",
        output=ModelDraft,
        effort="medium",
        max_tokens=16000,
    )
    await record_call(
        run,
        AGENT,
        provider=result.provider,
        model=result.model,
        usage=result.usage,
        latency_ms=result.latency_ms,
        models=models,
    )
    spec, warnings = build_spec(result.output, sources)
    counts = {
        c: sum(1 for v in spec.variables if v.confidence == c)
        for c in ("likely", "user", "uncertain", "assumed")
    }
    await run.emit(
        "agent.finished",
        AGENT,
        template=spec.template,
        title=spec.title,
        counts=counts,
        warnings=warnings,
    )
    return spec
