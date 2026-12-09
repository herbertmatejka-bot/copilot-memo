"""Phase 3 analytics on a hand-computed fixture (tolerance 1e-6)."""
from datetime import date

import pytest

from cmc.analytics import benchmarks, covenants, debt_service, in05, metrics, scorecard, signals
from cmc.extraction.checks import CheckReport
from cmc.models import (CompanyProfile, FilingDocument, InsolvencyProceeding, IsirResult, LoanRequest,
                        Signal, Statement)

TOL = 1e-6


def stmt(year=2024, **kw):
    base = dict(
        year=year, period_end=date(year, 12, 31), unit_original="tis. Kč", abbreviated=False,
        revenue_products_services=9000, revenue_goods=1000, operating_profit=800, depreciation=200,
        total_assets=8000, net_profit=500, equity=2500, provisions=500, liabilities=5000,
        bank_loans_long=2000, bank_loans_short=500, cash=300, short_term_fin_assets=200,
        interest_expense=100, current_assets=4000, short_term_liabilities=2500, inventories=1000,
        trade_receivables=1500, trade_payables=1000, income_tax=100, total_revenues=10500,
    )
    return Statement(**(base | kw))


@pytest.fixture
def ms():
    return metrics.compute_metrics([stmt(), stmt(2023, revenue_products_services=7200, revenue_goods=800)])


EXPECTED_2024 = {
    "revenue": 10000, "revenue_growth": 25.0, "ebitda": 1000, "ebitda_margin": 10.0, "ebit": 800,
    "ebit_margin": 8.0, "roa": 10.0, "roe": 20.0, "debt_ratio": 68.75, "equity_ratio": 31.25,
    "financial_debt": 2500, "net_debt": 2000, "net_debt_ebitda": 2.0, "interest_cover": 8.0,
    "current_ratio": 1.6, "quick_ratio": 1.2, "working_capital": 1500, "dso": 54.75, "dio": 36.5, "dpo": 36.5,
}


@pytest.mark.parametrize("name,value", EXPECTED_2024.items())
def test_each_metric(ms, name, value):
    m = metrics.get(ms, name, 2024)
    assert m.value == pytest.approx(value, abs=TOL)
    assert m.inputs, "every metric must carry its sources"
    assert m.formula


def test_all_metrics_covered(ms):
    assert {m.name for m in ms if m.year == 2024} == set(EXPECTED_2024) == set(metrics.LABELS)


def test_missing_and_zero_division_give_none():
    s = stmt(operating_profit=None, interest_expense=0, short_term_liabilities=0, equity=-100,
             revenue_products_services=None, revenue_goods=None)
    m = {x.name: x.value for x in metrics.year_metrics(s)}
    assert m["ebitda"] is None and m["ebitda_margin"] is None and m["net_debt_ebitda"] is None
    assert m["interest_cover"] is None and m["current_ratio"] is None
    assert m["roe"] is None  # negative equity
    assert m["revenue"] is None and m["dso"] is None
    assert m["revenue_growth"] is None  # no previous year


def test_financial_debt_unknown_in_abbreviated_statement():
    s = stmt(abbreviated=True, bank_loans_long=None, bank_loans_short=None, bonds=None)
    assert metrics.financial_debt(s) is None
    assert metrics.financial_debt(stmt(bank_loans_long=None, bank_loans_short=None)) == 0.0


def test_in05_value_and_zone():
    m = in05.compute(stmt())
    assert m.value == pytest.approx(1.325715909090909, abs=TOL)
    assert in05.zone(m.value) == "grey"
    assert in05.zone(1.61) == "value" and in05.zone(0.89) == "distress" and in05.zone(None) is None


def test_in05_zero_interest_caps_term_at_9():
    m = in05.compute(stmt(interest_expense=0))
    assert m.value == pytest.approx(1.325715909090909 - 0.32 + 0.36, abs=TOL)


def test_in05_falls_back_to_revenue():
    m = in05.compute(stmt(total_revenues=None))
    assert m.value == pytest.approx(1.325715909090909 - 0.21 * 500 / 8000, abs=TOL)
    assert "tržby" in m.formula


def test_annuity():
    assert debt_service.annuity_annual(5000, 6.5, 5) == pytest.approx(1173.9688931237206, abs=TOL)
    assert debt_service.annuity_annual(1200, 0, 2) == pytest.approx(600, abs=TOL)


def test_dscr_and_sensitivity():
    ms_, sens = debt_service.analyze(stmt(), LoanRequest(amount=5000, purpose="x", years=5, rate_pct=6.5))
    assert sens["dscr_base"] == pytest.approx(0.7064536699897249, abs=TOL)
    assert sens["dscr_conservative"] == pytest.approx(0.5073369682459432, abs=TOL)
    assert sens["dscr_ebitda_minus_10"] == pytest.approx(0.6279588177686444, abs=TOL)
    assert sens["dscr_ebitda_minus_20"] == pytest.approx(0.5494639655475638, abs=TOL)
    assert sens["dscr_rate_plus_2"] == pytest.approx(0.6761874462035572, abs=TOL)
    assert {m.name for m in ms_} == {"annuity_annual", "dscr", "dscr_conservative"}


def test_dscr_unknown_without_income_statement():
    _, sens = debt_service.analyze(stmt(operating_profit=None, abbreviated=True, income_tax=None),
                                   LoanRequest(amount=5000, purpose="x", years=5, rate_pct=6.5))
    assert all(v is None for v in sens.values())


def test_benchmarks_within_above_below():
    table = {("28", "equity_ratio"): {2022: 40.0, 2024: 30.0}}
    out = benchmarks.apply(metrics.year_metrics(stmt()), "28", table)
    er = next(m for m in out if m.name == "equity_ratio")
    assert er.benchmark == 30.0 and er.vs_benchmark == "within"  # 31.25 within ±10 % of 30
    assert benchmarks.compare(40, 30) == "above" and benchmarks.compare(20, 30) == "below"
    assert benchmarks.lookup("28", "equity_ratio", 2023, table) == 40.0  # latest year <= 2023
    assert benchmarks.lookup(None, "equity_ratio", 2024, table) is None
    assert next(m for m in out if m.name == "roa").benchmark is None


def _sig(code, severity, status="triggered"):
    return Signal(code=code, severity=severity, status=status, evidence="", sources=[])


def test_scorecard_grades():
    assert scorecard.score(1.7, [])[1] == "A"  # 0 points
    assert scorecard.score(1.2, [])[:2] == (2, "B")  # grey zone
    pts, grade, _ = scorecard.score(1.2, [_sig("negative_equity", "high"), _sig("revenue_drop", "medium")])
    assert (pts, grade) == (7, "D")
    assert scorecard.score(0.5, [_sig("a", "high"), _sig("b", "high")])[1] == "E"  # 4+6 = 10
    assert scorecard.score(None, [_sig("x", "low", "unknown")])[:2] == (2, "B")  # unknown signals ignored
    assert scorecard.score(1.7, [_sig("insolvency", "high")])[1] == "E"  # forced
    assert scorecard.RECOMMENDATION["C"] == "schválit s podmínkami"


def test_covenants():
    c = covenants.propose(2.0)
    assert c[0].startswith("Čistý dluh / EBITDA nejvýše 3,0x")
    assert covenants.propose(4.0)[0].startswith("Čistý dluh / EBITDA nejvýše 4,5x")  # cap
    assert "1,2x" in c[1] and len(c) == 3


def run_signals(stmts, **kw):
    ms_ = metrics.compute_metrics(stmts)
    args = dict(statements=stmts, metrics=ms_, in05=None, dscr=1.5,
                profile=CompanyProfile(ico="1", name="X", legal_form="s.r.o.", founded=date(2010, 1, 1), address=""),
                isir=IsirResult(status="none"), checks=[CheckReport(year=s.year, passed=True) for s in stmts],
                documents=[FilingDocument(number="SL1", doc_type="účetní závěrka [2025]", years=[2025],
                                          received_on=date(2026, 6, 1), detail_url="u", is_financial=True)],
                today=date(2026, 12, 8))
    return {s.code: s for s in signals.evaluate(**(args | kw))}


def test_signals_healthy_company():
    sig = run_signals([stmt(2025), stmt(2024, revenue_products_services=7200, revenue_goods=800)])
    assert sig["negative_equity"].status == "ok"
    assert sig["revenue_drop"].status == "ok" and sig["low_dscr"].status == "ok"
    assert sig["insolvency"].status == "ok" and sig["late_or_missing_filing"].status == "ok"
    assert sig["audit_qualification"].status == "unknown"
    assert len(sig) == len(signals.LABELS)


def test_signals_distressed_company():
    stmts = [stmt(2025, equity=-100, net_profit=-50, operating_profit=-400, revenue_products_services=5000),
             stmt(2024, net_profit=-10)]
    sig = run_signals(
        stmts, dscr=0.5,
        isir=IsirResult(status="found", proceedings=[InsolvencyProceeding(file_number="1 INS 1/2024",
                                                                          started=date(2024, 6, 1))]),
        profile=CompanyProfile(ico="1", name="X", legal_form="s.r.o.", founded=date(2025, 6, 1), address=""),
        documents=[FilingDocument(number="SL1", doc_type="účetní závěrka [2022]", years=[2022],
                                  received_on=date(2023, 6, 1), detail_url="u", is_financial=True)],
        checks=[CheckReport(year=2025, passed=False, failures=["x"])])
    for code in ("negative_equity", "losses_two_years", "revenue_drop", "low_dscr", "negative_ebitda",
                 "insolvency", "late_or_missing_filing", "young_company", "identity_check_failed"):
        assert sig[code].status == "triggered", code
    assert sig["high_leverage"].status == "unknown"  # EBITDA not positive


def test_signal_zero_interest_is_ok_and_missing_vzz_unknown():
    sig = run_signals([stmt(2025, interest_expense=0)])
    assert sig["low_interest_cover"].status == "ok"
    s = stmt(2025, abbreviated=True, operating_profit=None, depreciation=None, net_profit=None,
             revenue_products_services=None, revenue_goods=None, interest_expense=None, income_tax=None)
    sig = run_signals([s], dscr=None)
    for code in ("negative_ebitda", "low_interest_cover", "low_dscr", "revenue_drop", "losses_two_years"):
        assert sig[code].status == "unknown", code


def test_conservative_dscr_treats_omitted_short_loans_as_zero_in_full_statement():
    loan = LoanRequest(amount=5000, purpose="x", years=5, rate_pct=6.5)
    _, sens = debt_service.analyze(stmt(bank_loans_short=None), loan)
    assert sens["dscr_conservative"] == pytest.approx(sens["dscr_base"], abs=TOL)
    _, sens = debt_service.analyze(stmt(bank_loans_short=None, abbreviated=True), loan)
    assert sens["dscr_conservative"] is None


def test_scorecard_unknown_dscr_cannot_be_approved_outright():
    """Petr Fiala: no P&L -> DSCR unknown; grade B (schválit) must be lifted to the configured floor C."""
    pts, grade, bd = scorecard.score(None, [_sig("low_dscr", "high", "unknown"), _sig("low_current_ratio", "low")])
    assert (pts, grade) == (3, "C") and bd["floor"] == "C (low_dscr neověřeno)"
    assert scorecard.score(None, [_sig("low_dscr", "high", "unknown"), _sig("a", "high"), _sig("b", "high")])[1] == "D"
    assert scorecard.score(1.7, [_sig("low_dscr", "high", "ok")])[1] == "A"


def test_conservative_dscr_signal():
    """STATUS stavební: base DSCR 8,2x passes, conservative 0,80x fails the 1,2x covenant."""
    s = run_signals([stmt(2025), stmt(2024)], dscr=8.2, dscr_conservative=0.8)
    assert s["low_dscr_conservative"].status == "triggered" and "0,80x" in s["low_dscr_conservative"].evidence
    assert run_signals([stmt(2025)], dscr_conservative=1.5)["low_dscr_conservative"].status == "ok"
    assert run_signals([stmt(2025)], dscr_conservative=None)["low_dscr_conservative"].status == "unknown"


def test_covenants_add_drawdown_condition_when_repayment_unverified():
    c = covenants.propose(None, repayment_unverified=True)
    assert len(c) == 4 and c[3].startswith("Podmínka čerpání: před čerpáním doložit výkaz zisku a ztráty")
    assert len(covenants.propose(None)) == 3


def test_fiscal_year_is_explained_in_late_filing_signal():
    """Liberty Ostrava: FY 1. 4. 2021 – 31. 3. 2022 is year 2022 in statements, 2021 in Sbírka listin."""
    s = stmt(2022, period_end=date(2022, 3, 31))
    sig = run_signals([s], documents=[FilingDocument(number="SL238", doc_type="účetní závěrka [2021]", years=[2021],
                                                     received_on=date(2023, 11, 21), detail_url="u", is_financial=True)])
    ev = sig["late_or_missing_filing"].evidence
    assert sig["late_or_missing_filing"].status == "triggered" and "končící 31. 3. 2022, ve výkazech rok 2022" in ev


def test_points_label_czech_plural():
    from cmc.analytics.scorecard import points_label
    assert [points_label(n) for n in (0, 1, 2, 4, 5, 9)] == ["0 bodů", "1 bod", "2 body", "4 body", "5 bodů", "9 bodů"]
