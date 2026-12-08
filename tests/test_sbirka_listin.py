from datetime import date
from pathlib import Path

import pytest

from cmc.sources import sbirka_listin as sl

FIX = Path(__file__).parent / "fixtures" / "html"


def read(name):
    return (FIX / name).read_text(encoding="utf-8")


def test_subject_id_from_search():
    assert sl.parse_subject_id(read("search_05516269.html")) == "949174"
    assert sl.parse_subject_id(read("search_27082440.html")) == "701502"
    assert sl.parse_subject_id(read("search_notfound.html")) is None


@pytest.mark.parametrize("text,years", [
    ("účetní závěrka [2024] - předána prostřednictvím správce daně z příjmů k 06.07.2025", [2024]),
    ("účetní závěrka [2023] , výroční zpráva [2023] , zpráva auditora [2023]", [2023]),
    ("účetní závěrka , zpráva auditora r. 2009", [2009]),
    ("účetní závěrka , zpráva auditora r.2007", [2007]),
    ("účetní závěrka 2010 příloha+cash flow", [2010]),
    ("účetní závěrka , zpráva auditora r.2006 B 2033", [2006]),
    ("notářský zápis [NZ 417/2024] zakladatelská listina", []),
    ("ostatní rozhodnutí jediného společníka", []),
])
def test_parse_years(text, years):
    assert sl.parse_years(text) == years


def test_document_list_sro():
    docs = sl.parse_document_list(read("sl_list_949174.html"))
    assert len(docs) == 15
    d = docs[1]
    assert d.number == "C 140217/SL17/KSBR"
    assert d.years == [2024]
    assert d.is_financial
    assert d.created_on == date(2025, 7, 6)
    assert d.received_on == date(2025, 7, 15)
    assert d.filed_on == date(2025, 7, 15)
    assert d.detail_url.startswith("https://or.justice.cz/ias/ui/vypis-sl-detail?dokument=87344310")
    assert not docs[0].is_financial
    # missing "Došlo na soud" is None, not an error
    assert docs[3].received_on is None


def test_document_list_large_company_no_pagination():
    docs = sl.parse_document_list(read("sl_list_701502.html"))
    assert len(docs) == 93
    assert sum(d.is_financial for d in docs) >= 40


def test_pick_statements_latest_three_years():
    docs = sl.parse_document_list(read("sl_list_949174.html"))
    picked = sl.pick_financial_statements(docs, years=3)
    assert [d.years for d in picked] == [[2024], [2023], [2022]]


def test_pick_prefers_full_statement_over_notes_only():
    docs = sl.parse_document_list(read("sl_list_701502.html"))
    picked = {max(d.years): d for d in sl.pick_financial_statements(docs, years=20)}
    assert "příloha" not in picked[2014].doc_type.split(",")[0] or "zpráva auditora" in picked[2014].doc_type
    assert "účetní závěrka" in picked[2012].doc_type and "příloha" not in picked[2012].doc_type
    assert list(picked)[:3] == [2024, 2023, 2022]


def test_detail_files_with_xml():
    files = sl.parse_detail_files(read("sl_detail_87344310.html"))
    names = [f.name for f in files]
    assert len(files) == 3
    assert names[0].endswith(".xml") and files[0].size_kb == 6 and files[0].pages is None
    assert files[2].pages == 5
    assert all(f.url.startswith("https://or.justice.cz/ias/content/download?id=") for f in files)


def test_detail_files_single_pdf():
    files = sl.parse_detail_files(read("sl_detail_89522237.html"))
    assert len(files) == 1
    assert files[0].pages == 67 and files[0].name.endswith(".pdf")


def _doc(doc_type, filed):
    from cmc.models import FilingDocument
    return FilingDocument(number="X", doc_type=doc_type, years=sl.parse_years(doc_type),
                          filed_on=filed, detail_url="u", is_financial=sl.is_financial_type(doc_type))


def test_pick_skips_opening_balance_sheet():
    docs = [_doc("účetní závěrka [2026] zahajovací rozvaha", date(2026, 12, 1)),
            _doc("účetní závěrka [2025] , výroční zpráva [2025]", date(2026, 7, 1))]
    assert [d.years for d in sl.pick_financial_statements(docs)] == [[2025]]


def test_pick_prefers_individual_over_consolidated():
    docs = [_doc("účetní závěrka [2025] , výroční zpráva [2025] konsolidovaná", date(2026, 7, 8)),
            _doc("účetní závěrka [2025]", date(2026, 6, 1))]
    picked = sl.pick_financial_statements(docs)
    assert len(picked) == 1 and "konsolid" not in picked[0].doc_type


def test_unnamed_file_has_empty_name():
    html = '<table><tr><td><a href="/ias/content/download?id=abc">(603 kB, počet stran: 25)</a></td></tr></table>'
    f = sl.parse_detail_files(html)[0]
    assert f.name == "" and f.size_kb == 603 and f.pages == 25
