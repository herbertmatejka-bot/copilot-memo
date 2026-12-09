from datetime import date
from pathlib import Path

import pytest

from cmc.extraction import checks, xml_statements
from cmc.models import Statement

FIX = Path(__file__).parent / "fixtures" / "xml"


def stmt(**kw):
    base = dict(year=2024, period_end=date(2024, 12, 31), unit_original="tis. Kč", abbreviated=False)
    return Statement(**(base | kw))


def test_xml_full_scope_current_year():
    cur, prev = xml_statements.parse_file(FIX / "05516269_2024.xml")
    assert cur.year == 2024 and prev.year == 2023
    assert cur.total_assets == 224825 and cur.total_liabilities_equity == 224825
    assert cur.equity == 14720 and cur.profit_current == 1563
    assert cur.bank_loans_long == 72118 and cur.bank_loans_short == 27095
    assert cur.revenue_products_services == 256959 and cur.revenue_goods == 0
    assert cur.operating_profit == 13138 and cur.net_profit == 1563
    assert cur.interest_expense == 10235 and cur.income_tax == -329
    assert cur.cash == 9268 and cur.trade_receivables == 33219 and cur.trade_payables == 23423
    assert prev.total_assets == 223620 and prev.equity == 15770
    assert cur.sources["equity"].line == "A." and cur.sources["net_profit"].kind == "vzz"


def test_xml_identities_hold_for_ground_truth():
    cur, _ = xml_statements.parse_file(FIX / "05516269_2024.xml")
    rep = checks.check_statement(cur)
    assert rep.passed, rep.failures


def test_xml_abbreviated_scope_returns_none():
    xml = '<UcetniZaverka><VetaD uv_rozsah="Z" d_uv="31.12.2024"/><VetaUA c_radku="1" kc_netto="5"/></UcetniZaverka>'
    assert xml_statements.parse_xml(xml) is None


def test_checks_pass_on_consistent_statement():
    s = stmt(total_assets=100, total_liabilities_equity=100, fixed_assets=60, current_assets=39,
             equity=40, provisions=5, liabilities=54, profit_current=3, net_profit=3)
    assert checks.check_statement(s).passed


def test_checks_detect_each_failure():
    s = stmt(total_assets=100, total_liabilities_equity=110, fixed_assets=80, current_assets=40,
             equity=40, provisions=0, liabilities=20, profit_current=3, net_profit=7)
    rep = checks.check_statement(s)
    assert not rep.passed and len(rep.failures) == 4


def test_checks_tolerance_one_thousand():
    s = stmt(total_assets=1000, total_liabilities_equity=1001)
    assert checks.check_statement(s).passed


def test_checks_skip_missing_income_statement():
    s = stmt(total_assets=100, total_liabilities_equity=100, profit_current=3)
    rep = checks.check_statement(s)
    assert rep.passed and "VH rozvaha = VH VZZ" in rep.skipped


def test_xml_header_only_returns_none():
    """Filing whose XML carries only the header (Kofola 2024): no rows -> no ground truth, not zeros."""
    xml = ('<UcetniZaverka verze="06.03"><VetaD uv_rozsah="P" uv_vyhl="500" zdobd_od="1.1.2024" '
           'd_uv="31.12.2024" uz_rad="T" uv_mena="CZK"/></UcetniZaverka>')
    assert xml_statements.parse_xml(xml) is None
