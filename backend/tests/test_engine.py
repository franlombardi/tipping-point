"""The decision engine, checked against answers worked out by hand."""

import pytest

from app.engine.analysis import analyze, evaluate, sensitivity, tipping_points
from app.engine.finance import balance_after, monthly_payment
from app.engine.spec import DecisionSpec, Variable
from app.engine.summary import describe, fmt
from app.engine.templates import TEMPLATES, weighted_defs


def spec_for(template: str, /, **values: float) -> DecisionSpec:
    t = TEMPLATES[template]
    variables = [
        Variable.model_validate({**d.model_dump(), "value": values.get(d.key, d.default)})
        for d in t.var_defs
    ]
    return DecisionSpec(
        template=template,
        title="test",
        options=list(t.default_options),
        variables=variables,
    )


def test_monthly_payment_matches_standard_amortization() -> None:
    assert monthly_payment(100_000, 6, 30) == pytest.approx(599.55, abs=0.01)
    assert monthly_payment(12_000, 0, 1) == pytest.approx(1_000)
    assert monthly_payment(10_000, 5, 0) == 0


def test_balance_after_payments() -> None:
    assert balance_after(100_000, 0, 10, 60) == pytest.approx(50_000)
    assert balance_after(100_000, 6, 30, 360) == 0
    # After one payment almost nothing of a 30-year loan is repaid.
    assert balance_after(100_000, 6, 30, 1) == pytest.approx(100_000 + 500 - 599.55, abs=0.01)


SIMPLE_CAR = {
    "horizon_years": 3,
    "purchase_price": 30_000,
    "down_payment": 0,
    "loan_years": 0,  # cash
    "sales_tax": 10,
    "annual_depreciation": 10,
    "monthly_lease_payment": 300,
    "lease_due_at_signing": 1_000,
    "lease_term_years": 3,
    "lease_tax": 0,
    "annual_miles": 15_000,
    "lease_mile_cap": 12_000,
    "overage_per_mile": 0.2,
}


def test_lease_vs_buy_by_hand() -> None:
    ev = evaluate(spec_for("lease_vs_buy", **SIMPLE_CAR))
    lease, buy = ev.options
    # Buy: 30,000 cash + 3,000 tax - resale 30,000 * 0.9^3 (21,870) = 11,130
    assert buy.total == pytest.approx(11_130)
    # Lease: 300 * 36 + 1,000 signing + 3,000 extra miles * $0.20 * 3 years = 13,600
    assert lease.total == pytest.approx(13_600)
    assert (ev.winner, ev.margin) == (1, pytest.approx(2_470))
    assert ev.metric == "Total cost over 3 years"


def test_longer_horizon_needs_a_second_lease() -> None:
    ev = evaluate(spec_for("lease_vs_buy", **{**SIMPLE_CAR, "horizon_years": 4}))
    signing = next(i for i in ev.options[0].breakdown if i.label.startswith("Due at signing"))
    assert signing.amount == 2_000
    assert signing.label == "Due at signing (2 leases)"


def test_tipping_point_found_where_the_winner_flips() -> None:
    points = {t.key: t for t in tipping_points(spec_for("lease_vs_buy", **SIMPLE_CAR))}
    # Lease = 36p + 2,800 equals buy (11,130) at p = 231.39
    flip = points["monthly_lease_payment"]
    assert flip.value == pytest.approx(231.39, abs=0.01)
    assert (flip.winner_below, flip.winner_above) == ("Lease", "Buy")
    assert flip.current == 300
    # Leasing costs more than buying even under the mileage cap, so miles never flip it.
    assert "annual_miles" not in points


def test_sensitivity_is_ranked_by_swing() -> None:
    rows = sensitivity(spec_for("lease_vs_buy", **SIMPLE_CAR))
    swings = [r.swing for r in rows]
    assert swings == sorted(swings, reverse=True)
    assert rows[0].key in {"purchase_price", "monthly_lease_payment"}
    assert len(rows) <= 6


def test_rent_vs_buy_cash_purchase_with_flat_prices() -> None:
    ev = evaluate(
        spec_for(
            "rent_vs_buy",
            horizon_years=1,
            home_price=100_000,
            down_payment_pct=100,
            closing_cost_pct=0,
            selling_cost_pct=0,
            home_appreciation=0,
            property_tax_rate=0,
            maintenance_rate=0,
            home_insurance=0,
            hoa_monthly=0,
            investment_return=0,
            monthly_rent=1_000,
            renters_insurance=0,
        )
    )
    rent, buy = ev.options
    # Paying cash and selling at the same price a year later costs nothing; rent is 12,000.
    assert buy.total == pytest.approx(0)
    assert rent.total == pytest.approx(12_000)
    assert ev.winner == 1


def test_refinance_closing_costs_with_no_rate_benefit() -> None:
    ev = evaluate(
        spec_for(
            "refinance",
            loan_balance=120_000,
            current_rate=0,
            years_left=10,
            new_rate=0,
            new_term_years=10,
            closing_costs=1_000,
            horizon_years=10,
        )
    )
    keep, refi = ev.options
    assert (keep.total, refi.total) == (pytest.approx(120_000), pytest.approx(121_000))
    assert ev.winner == 0


def test_refinance_wins_when_rate_drops_enough() -> None:
    ev = evaluate(spec_for("refinance", current_rate=7.5, new_rate=5.5, closing_costs=5_000))
    assert ev.options[ev.winner].name == "Refinance"


def test_job_offer_adjusts_for_cost_of_living() -> None:
    zero = {
        f"{p}_{k}": 0
        for p in "ab"
        for k in ("bonus", "equity_per_year", "benefits", "commute_cost")
    }
    ev = evaluate(
        spec_for(
            "job_offer",
            **zero,
            a_salary=100_000,
            a_cost_of_living=100,
            b_salary=90_000,
            b_cost_of_living=80,
        )
    )
    a, b = ev.options
    assert a.total == pytest.approx(100_000)
    assert b.total == pytest.approx(112_500)  # 90,000 buys what 112,500 buys at average prices
    assert ev.better == "higher" and ev.winner == 1


def test_weighted_scores_out_of_100() -> None:
    options = ("City", "Suburb")
    defs = weighted_defs(["commute", "space"], options)
    values = {
        "weight_0": 10, "a_score_0": 8, "b_score_0": 6,
        "weight_1": 0, "a_score_1": 0, "b_score_1": 10,
    }  # fmt: skip
    spec = DecisionSpec(
        template="weighted",
        title="Where to live",
        options=list(options),
        variables=[
            Variable.model_validate({**d.model_dump(), "value": values[d.key]}) for d in defs
        ],
    )
    ev = evaluate(spec)
    assert [o.total for o in ev.options] == [pytest.approx(80), pytest.approx(60)]
    assert [i.label for i in ev.options[0].breakdown] == ["commute", "space"]
    # Space matters zero now; if it mattered as much as commute, Suburb would win.
    flip = next(t for t in tipping_points(spec) if t.key == "weight_1")
    assert flip.winner_above == "Suburb"


def test_identical_options_tie() -> None:
    zero = {f"{p}_{k}": 0 for p in "ab" for k in ("bonus", "equity_per_year", "commute_cost")}
    ev = evaluate(spec_for("job_offer", **zero))
    assert ev.winner == -1 and ev.margin == 0


def test_same_inputs_same_answer() -> None:
    spec = spec_for("rent_vs_buy")
    assert analyze(spec) == analyze(spec)


def test_summary_states_the_result_and_tipping_points() -> None:
    spec = spec_for("lease_vs_buy", **SIMPLE_CAR)
    text = describe(spec, analyze(spec))
    assert "Result: Buy wins by $2,470" in text
    assert "Monthly lease payment: Buy wins above $231/month" in text


def test_money_puts_the_minus_sign_first() -> None:
    assert fmt(-16265.4, "usd") == "-$16,265"
    assert fmt(499, "usd_per_month") == "$499/month"
    assert fmt(-0.25, "usd_per_mile") == "-$0.25/mile"
