"""Loan math used by several templates."""


def monthly_payment(principal: float, annual_rate_pct: float, years: float) -> float:
    """Fixed monthly payment that repays `principal` over `years` (standard amortization)."""
    months = round(years * 12)
    if principal <= 0 or months <= 0:
        return 0.0
    r = annual_rate_pct / 1200
    if r == 0:
        return principal / months
    return principal * r / (1 - (1 + r) ** -months)


def balance_after(
    principal: float, annual_rate_pct: float, years: float, months_paid: int
) -> float:
    """What is still owed after `months_paid` payments."""
    months = round(years * 12)
    if principal <= 0 or months <= 0 or months_paid >= months:
        return 0.0
    r = annual_rate_pct / 1200
    payment = monthly_payment(principal, annual_rate_pct, years)
    if r == 0:
        return max(0.0, principal - payment * months_paid)
    grown = (1 + r) ** months_paid
    return max(0.0, principal * grown - payment * (grown - 1) / r)
