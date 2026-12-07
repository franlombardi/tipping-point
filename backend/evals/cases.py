"""Eval cases: one YAML file per suite in evals/cases/, validated into these models."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

from app.agents.writer import SourceRef

CASES_DIR = Path(__file__).parent / "cases"

Suite = Literal["intake", "planner", "modeler", "fact_checker", "end_to_end"]
SUITES: tuple[Suite, ...] = ("intake", "planner", "modeler", "fact_checker", "end_to_end")
# Suites that use live web search. They cost the most, so they run only with --full.
FULL_ONLY: tuple[Suite, ...] = ("end_to_end",)


class BaseCase(BaseModel):
    id: str


class IntakeCase(BaseCase):
    question: str
    expect_mode: Literal["understand", "decide", "track"]
    expect_sensitive: bool | None = None
    max_questions: int | None = None


class PlannerCase(BaseCase):
    context: str
    must_cover: list[str]


class ModelerCase(BaseCase):
    context: str
    notes: str
    sources: list[SourceRef]
    expect_template: str
    expect_inputs: dict[str, float]
    expect_winner: int | None


class PlantedCheck(BaseModel):
    key: str
    value: float
    source: int
    expect: Literal["right", "wrong"]
    true_value: float | None = None


class FactCheckerCase(BaseCase):
    template: str
    checks: list[PlantedCheck]
    sources: list[SourceRef]


class EndToEndCase(BaseCase):
    question: str
    expect_mode: Literal["understand", "decide", "track"]


Case = IntakeCase | PlannerCase | ModelerCase | FactCheckerCase | EndToEndCase

CASE_MODELS: dict[Suite, type[BaseCase]] = {
    "intake": IntakeCase,
    "planner": PlannerCase,
    "modeler": ModelerCase,
    "fact_checker": FactCheckerCase,
    "end_to_end": EndToEndCase,
}


def load_cases(suite: Suite) -> list[BaseCase]:
    with (CASES_DIR / f"{suite}.yaml").open(encoding="utf-8") as f:
        raw = yaml.safe_load(f) or []
    model = CASE_MODELS[suite]
    cases = [model.model_validate(item) for item in raw]
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate case ids in {suite}.yaml")
    return cases
