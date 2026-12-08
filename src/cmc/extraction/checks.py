"""Accounting identity checks on an extracted Statement (plan 3.2)."""
from __future__ import annotations

from pydantic import BaseModel, Field

from cmc.models import Statement


class CheckReport(BaseModel):
    year: int
    passed: bool
    failures: list[str] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)  # checks that could not run (missing data)


def _fmt(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def _close(a: float, b: float, abs_tol: float, rel_tol: float) -> bool:
    return abs(a - b) <= max(abs_tol, rel_tol * max(abs(a), abs(b)))


def check_statement(s: Statement) -> CheckReport:
    failures: list[str] = []
    skipped: list[str] = []

    # 1) total assets = total liabilities and equity (1 tis. Kč or 0.1 %)
    if s.total_assets is not None and s.total_liabilities_equity is not None:
        if not _close(s.total_assets, s.total_liabilities_equity, 1.0, 0.001):
            failures.append(f"AKTIVA CELKEM {_fmt(s.total_assets)} ≠ PASIVA CELKEM "
                            f"{_fmt(s.total_liabilities_equity)}")
    else:
        skipped.append("aktiva = pasiva")

    # 2) fixed + current assets ≈ total assets (1 %; prepaid items / A. may be missing)
    if None not in (s.fixed_assets, s.current_assets, s.total_assets):
        parts = s.fixed_assets + s.current_assets
        # accruals (D.) and A. are not extracted, so only a large shortfall is suspicious
        if parts > s.total_assets * 1.01 or parts < s.total_assets * 0.90:
            failures.append(f"B. + C. = {_fmt(parts)} neodpovídá AKTIVA CELKEM {_fmt(s.total_assets)}")
    else:
        skipped.append("stálá + oběžná aktiva")

    # 3) equity + provisions + liabilities ≈ total liabilities and equity (1 %; accruals may be missing)
    if None not in (s.equity, s.liabilities, s.total_liabilities_equity):
        parts = s.equity + (s.provisions or 0.0) + s.liabilities
        total = s.total_liabilities_equity
        if not (total * 0.90 - 1 <= parts <= total * 1.01 + 1):
            failures.append(f"A. + B. + C. = {_fmt(parts)} neodpovídá PASIVA CELKEM {_fmt(total)}")
    else:
        skipped.append("vlastní kapitál + rezervy + závazky")

    # 4) profit in balance sheet = profit in income statement
    if s.profit_current is not None and s.net_profit is not None:
        if not _close(s.profit_current, s.net_profit, 1.0, 0.0):
            failures.append(f"VH běžného období v rozvaze {_fmt(s.profit_current)} ≠ VH ve VZZ "
                            f"{_fmt(s.net_profit)}")
    else:
        skipped.append("VH rozvaha = VH VZZ")

    return CheckReport(year=s.year, passed=not failures, failures=failures, skipped=skipped)
