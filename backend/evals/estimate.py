"""A rough cost estimate before spending anything, from typical token counts per case."""

from app.config import ModelsConfig, Tier
from app.cost import cost_usd
from app.estimate import TYPICAL_RUN, routes_for
from app.providers.base import Usage
from evals.cases import Suite
from evals.judge import JUDGE_PRESET, JUDGE_PROVIDER

# (tier, usage) for the agent under test, plus what the judge reads and writes per case.
PER_CASE: dict[Suite, list[tuple[Tier, Usage]]] = {
    "intake": [("balanced", Usage(input_tokens=1_100, output_tokens=500))],
    "planner": [("balanced", Usage(input_tokens=950, output_tokens=520))],
    "modeler": [("smart", Usage(input_tokens=3_000, output_tokens=1_500))],
    "fact_checker": [("balanced", Usage(input_tokens=1_500, output_tokens=600))],
    "injection": [("smart", Usage(input_tokens=2_500, output_tokens=1_500))],
    "end_to_end": list(TYPICAL_RUN.items()),
}
JUDGE_PER_CASE: dict[Suite, Usage] = {
    "intake": Usage(input_tokens=400, output_tokens=150),
    "planner": Usage(input_tokens=500, output_tokens=200),
    "end_to_end": Usage(input_tokens=4_000, output_tokens=800),
}


def rough_cost(models: ModelsConfig, provider: str, preset: str, counts: dict[Suite, int]) -> float:
    routes = routes_for(provider, models)
    judge_model = models.model_for("balanced", JUDGE_PROVIDER, JUDGE_PRESET)
    total = 0.0
    for suite, n in counts.items():
        per_case = 0.0
        for tier, usage in PER_CASE[suite]:
            real = routes[tier]
            model = models.model_for(tier, real, preset)
            per_case += cost_usd(usage, provider=real, model=model, models=models)
        if suite in JUDGE_PER_CASE:
            per_case += cost_usd(
                JUDGE_PER_CASE[suite], provider=JUDGE_PROVIDER, model=judge_model, models=models
            )
        total += per_case * n
    return round(total, 2)
