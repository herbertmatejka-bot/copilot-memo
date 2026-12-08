"""Financial ratios (plan 4.1). Pure functions, no I/O.

Conventions:
- money in tis. Kč; ratios with unit "%" are stored in percentage points (8.2 = 8.2 %);
- missing input or division by zero -> value None (never guessed);
- every Metric carries the SourceRefs of its inputs.
Simplifications (documented in README): EBIT = operating profit; DPO uses revenue instead of costs.
"""
from __future__ import annotations

from cmc.extraction.fields import BY_NAME
from cmc.models import Metric, SourceRef, Statement

LABELS = {
    "revenue": "Tržby",
    "revenue_growth": "Růst tržeb",
    "ebitda": "EBITDA",
    "ebitda_margin": "EBITDA marže",
    "ebit": "EBIT",
    "ebit_margin": "EBIT marže",
    "roa": "ROA",
    "roe": "ROE",
    "debt_ratio": "Celková zadluženost",
    "equity_ratio": "Podíl vlastního kapitálu",
    "financial_debt": "Finanční dluh",
    "net_debt": "Čistý dluh",
    "net_debt_ebitda": "Čistý dluh / EBITDA",
    "interest_cover": "Úrokové krytí",
    "current_ratio": "Běžná likvidita",
    "quick_ratio": "Pohotová likvidita",
    "working_capital": "Čistý pracovní kapitál",
    "dso": "Doba obratu pohledávek (DSO)",
    "dio": "Doba obratu zásob (DIO)",
    "dpo": "Doba obratu závazků (DPO)",
}


def ref(s: Statement, field: str) -> SourceRef:
    if field in s.sources:
        return s.sources[field]
    f = BY_NAME[field]
    return SourceRef(kind=f.kind, year=s.year, line=f.line)


def _div(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def _m(name: str, value: float | None, unit: str, year: int, formula: str, inputs: list[SourceRef]) -> Metric:
    return Metric(name=name, value=value, unit=unit, year=year, formula=formula, inputs=inputs)


def revenue(s: Statement) -> float | None:
    a, b = s.revenue_products_services, s.revenue_goods
    if a is None and b is None:
        return None
    return (a or 0.0) + (b or 0.0)


def ebitda(s: Statement) -> float | None:
    if s.operating_profit is None or s.depreciation is None:
        return None
    return s.operating_profit + s.depreciation


def financial_debt(s: Statement) -> float | None:
    parts = (s.bank_loans_long, s.bank_loans_short, s.bonds)
    if all(p is None for p in parts):
        # an unreported line in a complete balance sheet means zero; in an abbreviated one, unknown
        return 0.0 if (not s.abbreviated and s.liabilities is not None) else None
    if s.abbreviated and any(p is None for p in parts):
        return None
    return sum(p or 0.0 for p in parts)


def year_metrics(s: Statement, prev: Statement | None = None) -> list[Metric]:
    y = s.year
    rev = revenue(s)
    rev_refs = [ref(s, "revenue_products_services"), ref(s, "revenue_goods")]
    e = ebitda(s)
    e_refs = [ref(s, "operating_profit"), ref(s, "depreciation")]
    ebit = s.operating_profit
    fd = financial_debt(s)
    fd_refs = [ref(s, "bank_loans_long"), ref(s, "bank_loans_short"), ref(s, "bonds")]
    nd = None
    if fd is not None and s.cash is not None:
        nd = fd - s.cash - (s.short_term_fin_assets or 0.0)
    nd_refs = fd_refs + [ref(s, "cash"), ref(s, "short_term_fin_assets")]
    pct = lambda v: None if v is None else v * 100.0  # noqa: E731

    growth = None
    growth_refs = rev_refs
    if prev is not None:
        prev_rev = revenue(prev)
        g = _div(rev, prev_rev)
        growth = None if g is None or prev_rev is None or prev_rev <= 0 else pct(g - 1)
        growth_refs = rev_refs + [ref(prev, "revenue_products_services"), ref(prev, "revenue_goods")]

    cz = None if s.provisions is None and s.liabilities is None else (s.provisions or 0.0) + (s.liabilities or 0.0)
    out = [
        _m("revenue", rev, "tis. Kč", y, "tržby z výrobků a služeb + tržby za zboží", rev_refs),
        _m("revenue_growth", growth, "%", y, "tržby_t / tržby_t-1 − 1", growth_refs),
        _m("ebitda", e, "tis. Kč", y, "provozní VH + úpravy hodnot v provozní oblasti", e_refs),
        _m("ebitda_margin", pct(_div(e, rev)), "%", y, "EBITDA / tržby", e_refs + rev_refs),
        _m("ebit", ebit, "tis. Kč", y, "provozní výsledek hospodaření (zjednodušení)", [ref(s, "operating_profit")]),
        _m("ebit_margin", pct(_div(ebit, rev)), "%", y, "EBIT / tržby", [ref(s, "operating_profit")] + rev_refs),
        _m("roa", pct(_div(ebit, s.total_assets)), "%", y, "EBIT / aktiva celkem",
           [ref(s, "operating_profit"), ref(s, "total_assets")]),
        _m("roe", pct(_div(s.net_profit, s.equity)) if (s.equity or 0) > 0 else None, "%", y,
           "VH za účetní období / vlastní kapitál (jen při kladném VK)", [ref(s, "net_profit"), ref(s, "equity")]),
        _m("debt_ratio", pct(_div(cz, s.total_assets)), "%", y, "(rezervy + závazky) / aktiva celkem",
           [ref(s, "provisions"), ref(s, "liabilities"), ref(s, "total_assets")]),
        _m("equity_ratio", pct(_div(s.equity, s.total_assets)), "%", y, "vlastní kapitál / aktiva celkem",
           [ref(s, "equity"), ref(s, "total_assets")]),
        _m("financial_debt", fd, "tis. Kč", y, "bankovní úvěry dlouhodobé + krátkodobé + dluhopisy", fd_refs),
        _m("net_debt", nd, "tis. Kč", y, "finanční dluh − peněžní prostředky − krátkodobý finanční majetek", nd_refs),
        _m("net_debt_ebitda", _div(nd, e) if (e or 0) > 0 else None, "x", y,
           "čistý dluh / EBITDA (jen při kladné EBITDA)", nd_refs + e_refs),
        _m("interest_cover", _div(ebit, s.interest_expense) if (s.interest_expense or 0) > 0 else None, "x", y,
           "EBIT / nákladové úroky", [ref(s, "operating_profit"), ref(s, "interest_expense")]),
        _m("current_ratio", _div(s.current_assets, s.short_term_liabilities), "x", y,
           "oběžná aktiva / krátkodobé závazky", [ref(s, "current_assets"), ref(s, "short_term_liabilities")]),
        _m("quick_ratio",
           _div(None if s.current_assets is None or s.inventories is None else s.current_assets - s.inventories,
                s.short_term_liabilities), "x", y, "(oběžná aktiva − zásoby) / krátkodobé závazky",
           [ref(s, "current_assets"), ref(s, "inventories"), ref(s, "short_term_liabilities")]),
        _m("working_capital",
           None if s.current_assets is None or s.short_term_liabilities is None
           else s.current_assets - s.short_term_liabilities, "tis. Kč", y,
           "oběžná aktiva − krátkodobé závazky", [ref(s, "current_assets"), ref(s, "short_term_liabilities")]),
        _m("dso", None if (rev or 0) <= 0 or s.trade_receivables is None else s.trade_receivables / rev * 365,
           "dny", y, "pohledávky z obchodních vztahů / tržby × 365", [ref(s, "trade_receivables")] + rev_refs),
        _m("dio", None if (rev or 0) <= 0 or s.inventories is None else s.inventories / rev * 365,
           "dny", y, "zásoby / tržby × 365", [ref(s, "inventories")] + rev_refs),
        _m("dpo", None if (rev or 0) <= 0 or s.trade_payables is None else s.trade_payables / rev * 365,
           "dny", y, "závazky z obchodních vztahů / tržby × 365 (zjednodušení: tržby místo nákladů)",
           [ref(s, "trade_payables")] + rev_refs),
    ]
    return out


def compute_metrics(statements: list[Statement]) -> list[Metric]:
    """Metrics for every year; growth uses the immediately preceding year when available."""
    by_year = {s.year: s for s in statements}
    out: list[Metric] = []
    for y in sorted(by_year, reverse=True):
        out += year_metrics(by_year[y], by_year.get(y - 1))
    return out


def get(metrics: list[Metric], name: str, year: int | None = None) -> Metric | None:
    cands = [m for m in metrics if m.name == name and (year is None or m.year == year)]
    return max(cands, key=lambda m: m.year) if cands else None
