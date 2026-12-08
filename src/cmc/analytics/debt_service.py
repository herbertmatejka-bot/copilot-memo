"""Debt service of the requested loan (plan 4.3). Pure functions.

Assumption stated in the memo: principal repayments of existing loans are not known from the
statements. The base DSCR covers only reported interest + the new loan's annuity; the conservative
variant also counts short-term bank loans as repayable within one year.
"""
from __future__ import annotations

from cmc.analytics.metrics import ebitda, ref
from cmc.models import LoanRequest, Metric, SourceRef, Statement


def annuity_annual(amount: float, rate_pct: float, years: int) -> float:
    """Annual payment of a monthly annuity: 12 · L·r / (1 − (1+r)^−n), r = rate/12, n = years·12."""
    n = years * 12
    r = rate_pct / 100.0 / 12.0
    if r == 0:
        return amount / years
    return 12.0 * amount * r / (1.0 - (1.0 + r) ** (-n))


def _dscr(cash_flow: float | None, debt_service: float | None) -> float | None:
    if cash_flow is None or debt_service is None or debt_service <= 0:
        return None
    return cash_flow / debt_service


def analyze(s: Statement, loan: LoanRequest) -> tuple[list[Metric], dict[str, float | None]]:
    """Return (metrics, sensitivity). Uses the given (latest) statement."""
    y = s.year
    loan_ref = SourceRef(kind="input")
    pay = annuity_annual(loan.amount, loan.rate_pct, loan.years)
    pay_stress = annuity_annual(loan.amount, loan.rate_pct + 2.0, loan.years)
    e = ebitda(s)
    tax = s.income_tax if s.income_tax is not None else (0.0 if not s.abbreviated and e is not None else None)
    interest = s.interest_expense if s.interest_expense is not None else (0.0 if e is not None else None)
    cf = None if e is None or tax is None else e - tax
    base_ds = None if interest is None else interest + pay
    # an omitted line in a complete balance sheet means zero (the model skips empty rows)
    short = s.bank_loans_short
    if short is None and not s.abbreviated and s.liabilities is not None:
        short = 0.0
    cons_ds = None if base_ds is None or short is None else base_ds + short
    refs = [ref(s, "operating_profit"), ref(s, "depreciation"), ref(s, "income_tax"),
            ref(s, "interest_expense"), loan_ref]

    def scaled(k: float) -> float | None:
        return None if e is None or tax is None else e * k - tax

    sens = {
        "dscr_base": _dscr(cf, base_ds),
        "dscr_conservative": _dscr(cf, cons_ds),
        "dscr_ebitda_minus_10": _dscr(scaled(0.9), base_ds),
        "dscr_ebitda_minus_20": _dscr(scaled(0.8), base_ds),
        "dscr_rate_plus_2": _dscr(cf, None if interest is None else interest + pay_stress),
    }
    metrics = [
        Metric(name="annuity_annual", value=pay, unit="tis. Kč", year=y,
               formula=f"měsíční anuita × 12; {loan.amount:g} tis. Kč, {loan.rate_pct:g} % p. a., {loan.years} let",
               inputs=[loan_ref]),
        Metric(name="dscr", value=sens["dscr_base"], unit="x", year=y,
               formula="(EBITDA − daň z příjmů) / (nákladové úroky + roční anuita nového úvěru)", inputs=refs),
        Metric(name="dscr_conservative", value=sens["dscr_conservative"], unit="x", year=y,
               formula="(EBITDA − daň) / (úroky + anuita + krátkodobé bankovní úvěry)",
               inputs=refs + [ref(s, "bank_loans_short")]),
    ]
    return metrics, sens
