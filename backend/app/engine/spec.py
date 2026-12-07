"""Typed inputs and outputs of the decision engine."""

from typing import Literal

from pydantic import BaseModel, Field

Unit = Literal[
    "usd",
    "usd_per_month",
    "usd_per_year",
    "usd_per_mile",
    "percent",
    "years",
    "miles_per_year",
    "index",
    "score",
]

# verified / likely / uncertain come from the fact-checker. "user" means you told us.
# "assumed" means nobody researched it: a typical value you should adjust.
Confidence = Literal["verified", "likely", "uncertain", "user", "assumed"]

Better = Literal["lower", "higher"]


class VarDef(BaseModel):
    """A template's definition of one input: what it means and its sensible range."""

    key: str
    label: str
    unit: Unit
    default: float
    min: float
    max: float
    step: float
    help: str = ""


class Variable(BaseModel):
    """One input of a specific decision, with where its value came from."""

    key: str
    label: str
    unit: Unit
    value: float
    min: float
    max: float
    step: float
    help: str = ""
    source_ids: list[int] = Field(default_factory=list)
    confidence: Confidence = "uncertain"
    note: str = ""


class DecisionSpec(BaseModel):
    template: str
    title: str
    options: list[str] = Field(min_length=2, max_length=2)
    variables: list[Variable]

    def values(self) -> dict[str, float]:
        return {v.key: v.value for v in self.variables}


class LineItem(BaseModel):
    label: str
    amount: float


class OptionResult(BaseModel):
    name: str
    total: float
    breakdown: list[LineItem]


class Evaluation(BaseModel):
    metric: str
    better: Better
    options: list[OptionResult]
    winner: int  # index into options; -1 for an exact tie
    margin: float  # how much better the winner is, in the metric's unit


class TippingPoint(BaseModel):
    """Where the answer flips if this one input changes (others held fixed)."""

    key: str
    label: str
    unit: Unit
    value: float
    current: float
    winner_below: str
    winner_above: str


class Sensitivity(BaseModel):
    """How far the winner's advantage moves across this input's range."""

    key: str
    label: str
    unit: Unit
    advantage_at_min: float
    advantage_at_max: float
    swing: float


class Analysis(BaseModel):
    evaluation: Evaluation
    tipping_points: list[TippingPoint]
    sensitivity: list[Sensitivity]
