"""Calculation templates. Each one turns a set of input values into two option totals.

Rules for every template:
- Pure functions of the input values: same inputs, same answer, no model calls.
- Every total is itemized, so the UI can show where the money goes.
- Costs that are about the same for both options are left out and said so in the description.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from app.engine.finance import balance_after, monthly_payment
from app.engine.spec import Better, LineItem, VarDef

Values = dict[str, float]
Compute = Callable[[Values], tuple[list[LineItem], list[LineItem]]]


@dataclass(frozen=True)
class Template:
    key: str
    name: str
    description: str
    default_options: tuple[str, str]
    better: Better
    var_defs: list[VarDef]
    compute: Compute
    metric: Callable[[Values], str]
    # Templates whose inputs depend on the decision (e.g. weighted criteria) build them per spec.
    dynamic: bool = field(default=False)
    # Inputs set by the market that drift over time (rates, prices, offers). Keep track
    # re-checks these even when research gave no source, and never re-checks your own plans.
    market: frozenset[str] = field(default=frozenset())


def years(values: Values, key: str = "horizon_years") -> int:
    return max(1, round(values[key]))


# Lease vs buy (car) ---------------------------------------------------------------------


def lease_vs_buy(v: Values) -> tuple[list[LineItem], list[LineItem]]:
    h = years(v)
    price = v["purchase_price"]
    down = min(v["down_payment"], price)
    financed = price - down

    if v["loan_years"] >= 1:
        months = min(h * 12, round(v["loan_years"] * 12))
        payments = monthly_payment(financed, v["loan_rate"], v["loan_years"]) * months
        payoff = balance_after(financed, v["loan_rate"], v["loan_years"], months)
        loan_label = "Loan payments"
    else:
        payments, payoff, loan_label = financed, 0.0, "Rest of the price, paid in cash"
    resale = price * (1 - v["annual_depreciation"] / 100) ** h

    buy = [
        LineItem(label="Down payment", amount=down),
        LineItem(label="Sales or title tax", amount=price * v["sales_tax"] / 100),
        LineItem(label=loan_label, amount=payments),
    ]
    if payoff > 0:
        buy.append(LineItem(label="Loan payoff when you sell", amount=payoff))
    buy.append(LineItem(label=f"Resale value after {h} years", amount=-resale))

    leases = math.ceil(h / max(1, round(v["lease_term_years"])) - 1e-9)
    lease_payments = v["monthly_lease_payment"] * 12 * h
    signing = v["lease_due_at_signing"] * leases
    lease = [
        LineItem(label="Monthly lease payments", amount=lease_payments),
        LineItem(
            label=f"Due at signing ({leases} lease{'s' if leases > 1 else ''})", amount=signing
        ),
        LineItem(
            label="Tax on lease payments", amount=(lease_payments + signing) * v["lease_tax"] / 100
        ),
        LineItem(
            label="Extra-mileage charges",
            amount=max(0.0, v["annual_miles"] - v["lease_mile_cap"]) * v["overage_per_mile"] * h,
        ),
    ]
    return lease, buy


LEASE_VS_BUY = Template(
    key="lease_vs_buy",
    name="Lease vs buy a car",
    description=(
        "Total cost of leasing (renewing the lease as needed) versus buying, over the years you "
        "plan to drive. Insurance, fuel or charging, registration and maintenance are left out "
        "because they are about the same either way."
    ),
    default_options=("Lease", "Buy"),
    better="lower",
    metric=lambda v: f"Total cost over {years(v)} years",
    compute=lease_vs_buy,
    market=frozenset(
        {"purchase_price", "loan_rate", "monthly_lease_payment", "lease_due_at_signing"}
    ),
    var_defs=[
        VarDef(
            key="horizon_years",
            label="Years you'll drive this car",
            unit="years",
            default=6,
            min=1,
            max=12,
            step=1,
        ),
        VarDef(
            key="annual_miles",
            label="Miles you drive per year",
            unit="miles_per_year",
            default=12000,
            min=3000,
            max=30000,
            step=500,
        ),
        VarDef(
            key="purchase_price",
            label="Purchase price",
            unit="usd",
            default=40000,
            min=10000,
            max=120000,
            step=500,
        ),
        VarDef(
            key="down_payment",
            label="Down payment if buying",
            unit="usd",
            default=5000,
            min=0,
            max=50000,
            step=500,
        ),
        VarDef(
            key="loan_rate",
            label="Car loan interest rate",
            unit="percent",
            default=6.5,
            min=0,
            max=15,
            step=0.1,
        ),
        VarDef(
            key="loan_years",
            label="Loan length (0 = pay cash)",
            unit="years",
            default=5,
            min=0,
            max=8,
            step=1,
        ),
        VarDef(
            key="sales_tax",
            label="Sales or title tax when buying",
            unit="percent",
            default=7,
            min=0,
            max=12,
            step=0.1,
        ),
        VarDef(
            key="annual_depreciation",
            label="Value lost per year",
            unit="percent",
            default=15,
            min=3,
            max=35,
            step=0.5,
            help="How fast the car loses resale value each year.",
        ),
        VarDef(
            key="monthly_lease_payment",
            label="Monthly lease payment",
            unit="usd_per_month",
            default=400,
            min=100,
            max=1500,
            step=10,
        ),
        VarDef(
            key="lease_due_at_signing",
            label="Due at signing, per lease",
            unit="usd",
            default=3000,
            min=0,
            max=10000,
            step=100,
        ),
        VarDef(
            key="lease_term_years",
            label="Lease length",
            unit="years",
            default=3,
            min=1,
            max=5,
            step=1,
        ),
        VarDef(
            key="lease_mile_cap",
            label="Lease mileage limit per year",
            unit="miles_per_year",
            default=12000,
            min=5000,
            max=20000,
            step=500,
        ),
        VarDef(
            key="overage_per_mile",
            label="Charge per extra mile",
            unit="usd_per_mile",
            default=0.25,
            min=0,
            max=0.5,
            step=0.01,
        ),
        VarDef(
            key="lease_tax",
            label="Tax on lease payments",
            unit="percent",
            default=7,
            min=0,
            max=12,
            step=0.1,
        ),
    ],
)


# Rent vs buy (home) ---------------------------------------------------------------------


def rent_vs_buy(v: Values) -> tuple[list[LineItem], list[LineItem]]:
    h = years(v)
    price = v["home_price"]
    down = price * v["down_payment_pct"] / 100
    closing = price * v["closing_cost_pct"] / 100
    loan = price - down
    months = min(h * 12, round(v["mortgage_years"] * 12))
    payments = monthly_payment(loan, v["mortgage_rate"], v["mortgage_years"]) * months
    payoff = balance_after(loan, v["mortgage_rate"], v["mortgage_years"], months)
    growth = 1 + v["home_appreciation"] / 100
    value_sum = sum(price * growth**t for t in range(h))
    sale = price * growth**h * (1 - v["selling_cost_pct"] / 100)
    lost_returns = (down + closing) * ((1 + v["investment_return"] / 100) ** h - 1)

    buy = [
        LineItem(label="Down payment", amount=down),
        LineItem(label="Closing costs", amount=closing),
        LineItem(label="Mortgage payments", amount=payments),
        LineItem(label="Property tax", amount=value_sum * v["property_tax_rate"] / 100),
        LineItem(label="Maintenance", amount=value_sum * v["maintenance_rate"] / 100),
        LineItem(
            label="Insurance and HOA", amount=(v["home_insurance"] + v["hoa_monthly"] * 12) * h
        ),
        LineItem(label="Investment returns lost on cash put down", amount=lost_returns),
        LineItem(label="Mortgage payoff when you sell", amount=payoff),
        LineItem(label=f"Sale price after {h} years, minus selling costs", amount=-sale),
    ]
    rent_growth = 1 + v["rent_growth"] / 100
    rent = [
        LineItem(
            label="Rent", amount=sum(v["monthly_rent"] * 12 * rent_growth**t for t in range(h))
        ),
        LineItem(label="Renter's insurance", amount=v["renters_insurance"] * h),
    ]
    return rent, buy


RENT_VS_BUY = Template(
    key="rent_vs_buy",
    name="Rent vs buy a home",
    description=(
        "Net cost of renting versus buying over the years you plan to stay, including what the "
        "down payment would have earned if invested. Utilities and moving costs are left out."
    ),
    default_options=("Rent", "Buy"),
    better="lower",
    metric=lambda v: f"Net cost over {years(v)} years",
    compute=rent_vs_buy,
    market=frozenset({"home_price", "mortgage_rate", "monthly_rent"}),
    var_defs=[
        VarDef(
            key="horizon_years",
            label="Years you'll stay",
            unit="years",
            default=7,
            min=1,
            max=30,
            step=1,
        ),
        VarDef(
            key="home_price",
            label="Home price",
            unit="usd",
            default=400000,
            min=50000,
            max=2000000,
            step=5000,
        ),
        VarDef(
            key="down_payment_pct",
            label="Down payment",
            unit="percent",
            default=20,
            min=0,
            max=100,
            step=1,
        ),
        VarDef(
            key="mortgage_rate",
            label="Mortgage rate",
            unit="percent",
            default=6.5,
            min=0,
            max=12,
            step=0.05,
        ),
        VarDef(
            key="mortgage_years",
            label="Mortgage length",
            unit="years",
            default=30,
            min=10,
            max=30,
            step=5,
        ),
        VarDef(
            key="property_tax_rate",
            label="Property tax per year",
            unit="percent",
            default=1.0,
            min=0,
            max=4,
            step=0.05,
        ),
        VarDef(
            key="maintenance_rate",
            label="Maintenance per year",
            unit="percent",
            default=1.0,
            min=0,
            max=4,
            step=0.1,
        ),
        VarDef(
            key="home_insurance",
            label="Home insurance",
            unit="usd_per_year",
            default=2000,
            min=0,
            max=10000,
            step=100,
        ),
        VarDef(
            key="hoa_monthly",
            label="HOA fee",
            unit="usd_per_month",
            default=0,
            min=0,
            max=2000,
            step=10,
        ),
        VarDef(
            key="closing_cost_pct",
            label="Closing costs when buying",
            unit="percent",
            default=3,
            min=0,
            max=8,
            step=0.1,
        ),
        VarDef(
            key="selling_cost_pct",
            label="Costs when selling",
            unit="percent",
            default=6,
            min=0,
            max=10,
            step=0.1,
        ),
        VarDef(
            key="home_appreciation",
            label="Home price growth per year",
            unit="percent",
            default=3,
            min=-5,
            max=10,
            step=0.1,
        ),
        VarDef(
            key="monthly_rent",
            label="Monthly rent",
            unit="usd_per_month",
            default=2200,
            min=300,
            max=10000,
            step=25,
        ),
        VarDef(
            key="rent_growth",
            label="Rent increase per year",
            unit="percent",
            default=3,
            min=0,
            max=10,
            step=0.1,
        ),
        VarDef(
            key="renters_insurance",
            label="Renter's insurance",
            unit="usd_per_year",
            default=200,
            min=0,
            max=1000,
            step=10,
        ),
        VarDef(
            key="investment_return",
            label="Return if the cash were invested",
            unit="percent",
            default=5,
            min=0,
            max=12,
            step=0.1,
        ),
    ],
)


# Refinance ------------------------------------------------------------------------------


def refinance(v: Values) -> tuple[list[LineItem], list[LineItem]]:
    h = years(v)
    balance = v["loan_balance"]

    def loan_cost(rate: float, term: float) -> tuple[float, float]:
        months = min(h * 12, round(term * 12))
        return (
            monthly_payment(balance, rate, term) * months,
            balance_after(balance, rate, term, months),
        )

    keep_paid, keep_left = loan_cost(v["current_rate"], v["years_left"])
    new_paid, new_left = loan_cost(v["new_rate"], v["new_term_years"])
    keep = [
        LineItem(label="Payments on the current loan", amount=keep_paid),
        LineItem(label=f"Still owed after {h} years", amount=keep_left),
    ]
    refi = [
        LineItem(label="Closing costs", amount=v["closing_costs"]),
        LineItem(label="Payments on the new loan", amount=new_paid),
        LineItem(label=f"Still owed after {h} years", amount=new_left),
    ]
    return keep, refi


REFINANCE = Template(
    key="refinance",
    name="Refinance a loan",
    description=(
        "What you pay over the years you keep the loan, plus what you still owe at the end, for "
        "your current loan versus a new one. A lower monthly payment over a longer term is not "
        "automatically cheaper; this compares total money out."
    ),
    default_options=("Keep current loan", "Refinance"),
    better="lower",
    metric=lambda v: f"Paid plus still owed after {years(v)} years",
    compute=refinance,
    market=frozenset({"new_rate", "closing_costs"}),
    var_defs=[
        VarDef(
            key="horizon_years",
            label="Years you'll keep the loan",
            unit="years",
            default=7,
            min=1,
            max=30,
            step=1,
        ),
        VarDef(
            key="loan_balance",
            label="Loan balance today",
            unit="usd",
            default=300000,
            min=10000,
            max=2000000,
            step=5000,
        ),
        VarDef(
            key="current_rate",
            label="Current interest rate",
            unit="percent",
            default=7,
            min=0,
            max=15,
            step=0.05,
        ),
        VarDef(
            key="years_left",
            label="Years left on current loan",
            unit="years",
            default=27,
            min=1,
            max=30,
            step=1,
        ),
        VarDef(
            key="new_rate",
            label="New interest rate",
            unit="percent",
            default=6,
            min=0,
            max=15,
            step=0.05,
        ),
        VarDef(
            key="new_term_years",
            label="New loan length",
            unit="years",
            default=30,
            min=5,
            max=30,
            step=5,
        ),
        VarDef(
            key="closing_costs",
            label="Closing costs to refinance",
            unit="usd",
            default=6000,
            min=0,
            max=30000,
            step=250,
        ),
    ],
)


# Job offer ------------------------------------------------------------------------------


def job_offer(v: Values) -> tuple[list[LineItem], list[LineItem]]:
    keep_equity = 1 - v["equity_haircut"] / 100

    def offer(p: str) -> list[LineItem]:
        col = max(v[f"{p}_cost_of_living"], 1) / 100
        items = [
            LineItem(label="Salary", amount=v[f"{p}_salary"]),
            LineItem(label="Bonus", amount=v[f"{p}_bonus"]),
            LineItem(
                label="Equity, after risk discount", amount=v[f"{p}_equity_per_year"] * keep_equity
            ),
            LineItem(label="Benefits", amount=v[f"{p}_benefits"]),
            LineItem(label="Commute cost", amount=-v[f"{p}_commute_cost"]),
        ]
        cash = sum(i.amount for i in items)
        items.append(LineItem(label="Cost-of-living adjustment", amount=cash / col - cash))
        return items

    return offer("a"), offer("b")


def _offer_defs(p: str, name: str) -> list[VarDef]:
    return [
        VarDef(
            key=f"{p}_salary",
            label=f"{name}: salary",
            unit="usd_per_year",
            default=100000,
            min=0,
            max=500000,
            step=1000,
        ),
        VarDef(
            key=f"{p}_bonus",
            label=f"{name}: expected bonus",
            unit="usd_per_year",
            default=0,
            min=0,
            max=200000,
            step=1000,
        ),
        VarDef(
            key=f"{p}_equity_per_year",
            label=f"{name}: equity per year",
            unit="usd_per_year",
            default=0,
            min=0,
            max=300000,
            step=1000,
        ),
        VarDef(
            key=f"{p}_benefits",
            label=f"{name}: benefits value",
            unit="usd_per_year",
            default=10000,
            min=0,
            max=60000,
            step=500,
            help="Retirement match, health insurance and similar, per year.",
        ),
        VarDef(
            key=f"{p}_commute_cost",
            label=f"{name}: commute cost",
            unit="usd_per_year",
            default=2000,
            min=0,
            max=20000,
            step=250,
        ),
        VarDef(
            key=f"{p}_cost_of_living",
            label=f"{name}: cost-of-living index",
            unit="index",
            default=100,
            min=50,
            max=250,
            step=1,
            help="100 = national average. Higher means your money buys less.",
        ),
    ]


JOB_OFFER = Template(
    key="job_offer",
    name="Compare two job offers",
    description=(
        "Yearly value of each offer: pay, bonus, risk-discounted equity and benefits, minus "
        "commuting, adjusted for local cost of living. Growth, culture and fit aren't money; "
        "use the weighted comparison for those."
    ),
    default_options=("Offer A", "Offer B"),
    better="higher",
    metric=lambda v: "Yearly value, adjusted for cost of living",
    compute=job_offer,
    var_defs=[
        *_offer_defs("a", "Offer A"),
        *_offer_defs("b", "Offer B"),
        VarDef(
            key="equity_haircut",
            label="Risk discount on equity",
            unit="percent",
            default=50,
            min=0,
            max=100,
            step=5,
            help="Startup equity is often worth far less than its paper value.",
        ),
    ],
)


# Weighted criteria (any other decision) --------------------------------------------------


def criteria_count(v: Values) -> int:
    return sum(1 for k in v if k.startswith("weight_"))


def weighted(v: Values) -> tuple[list[LineItem], list[LineItem]]:
    n = criteria_count(v)
    total_weight = sum(v[f"weight_{i}"] for i in range(n)) or 1.0

    def option(p: str) -> list[LineItem]:
        # Score out of 100: weighted average of 0-10 scores, times 10.
        return [
            LineItem(
                label=f"Criterion {i + 1}",
                amount=v[f"weight_{i}"] * v[f"{p}_score_{i}"] * 10 / total_weight,
            )
            for i in range(n)
        ]

    return option("a"), option("b")


def weighted_defs(criteria: list[str], options: tuple[str, str]) -> list[VarDef]:
    defs: list[VarDef] = []
    for i, name in enumerate(criteria):
        defs.append(
            VarDef(
                key=f"weight_{i}",
                label=f"How much {name} matters",
                unit="score",
                default=5,
                min=0,
                max=10,
                step=1,
            )
        )
        defs.append(
            VarDef(
                key=f"a_score_{i}",
                label=f"{options[0]}: {name}",
                unit="score",
                default=5,
                min=0,
                max=10,
                step=0.5,
            )
        )
        defs.append(
            VarDef(
                key=f"b_score_{i}",
                label=f"{options[1]}: {name}",
                unit="score",
                default=5,
                min=0,
                max=10,
                step=0.5,
            )
        )
    return defs


WEIGHTED = Template(
    key="weighted",
    name="Weighted comparison",
    description=(
        "For decisions that aren't mainly about money: each option gets a 0 to 10 score on each "
        "criterion, and each criterion a 0 to 10 importance. The result is a score out of 100."
    ),
    default_options=("Option A", "Option B"),
    better="higher",
    metric=lambda v: "Weighted score out of 100",
    compute=weighted,
    var_defs=[],
    dynamic=True,
)


TEMPLATES: dict[str, Template] = {
    t.key: t for t in (LEASE_VS_BUY, RENT_VS_BUY, REFINANCE, JOB_OFFER, WEIGHTED)
}
