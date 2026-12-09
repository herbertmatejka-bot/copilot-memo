from datetime import date
from pathlib import Path

from cmc import pipeline
from cmc.models import FilingDocument


def doc(number, doc_type, years, filed):
    return FilingDocument(number=number, doc_type=doc_type, years=years, filed_on=filed, detail_url="u",
                          is_financial=True)


def test_audit_found_in_separate_filing(monkeypatch):
    """STATUS / Mlékárna: the statements filing has no auditor's report, a separate filing has it."""
    fs = doc("SL120", "účetní závěrka [2024]", [2024], date(2025, 6, 1))
    rep = doc("SL119", "výroční zpráva [2024] , zpráva auditora [2024]", [2024], date(2025, 6, 2))
    old = doc("SL111", "zpráva auditora 2022", [2022], date(2023, 6, 1))
    calls = []

    def fake_extract(ico, paths, refresh=False, allow_scan=False):
        calls.append((paths, allow_scan))
        return {"opinion": "bez výhrad", "going_concern": False} if paths == [Path("rep.pdf")] else None

    monkeypatch.setattr(pipeline.audit_mod, "extract", fake_extract)
    monkeypatch.setattr(pipeline.sl, "download", lambda ico, d, refresh=False: [Path("rep.pdf")] if d is rep else [])
    dr = pipeline.DocResult(doc=fs, files=[Path("fs.pdf")])
    out = pipeline._find_audit("1", dr, [fs, rep, old])
    assert out == {"opinion": "bez výhrad", "going_concern": False, "document": "SL119"}
    assert calls[0] == ([Path("fs.pdf")], False) and calls[1] == ([Path("rep.pdf")], True)


def test_no_auditor_report_in_registry(monkeypatch):
    monkeypatch.setattr(pipeline.audit_mod, "extract", lambda *a, **k: None)
    fs = doc("SL33", "účetní závěrka [2025]", [2025], date(2026, 6, 1))
    assert pipeline._find_audit("1", pipeline.DocResult(doc=fs), [fs]) == {"not_in_registry": True, "last_report_filed": None}


def test_audited_filing_allows_scanned_pages(monkeypatch):
    """Alza: the auditor's report is a scan inside the annual report (doc type says it is there)."""
    seen = {}
    monkeypatch.setattr(pipeline.audit_mod, "extract",
                        lambda ico, paths, refresh=False, allow_scan=False: seen.setdefault("scan", allow_scan) and None)
    fs = doc("SL91", "účetní závěrka [2024] , výroční zpráva [2024] , zpráva auditora [2024]", [2024], date(2025, 6, 1))
    assert pipeline._find_audit("1", pipeline.DocResult(doc=fs), [fs]) is None  # report exists, not readable
    assert seen["scan"] is True


def test_fiscal_year_report_labelled_previous_year(monkeypatch):
    """STATUS: FY 2024/2025 statements are year 2025, the auditor's report is filed as [2024]."""
    fs = doc("SL120", "účetní závěrka [2025]", [2025], date(2026, 1, 20))
    rep = doc("SL119", "výroční zpráva [2024] , zpráva auditora [2024] 2024/2025", [2024], date(2025, 12, 18))
    monkeypatch.setattr(pipeline.sl, "download", lambda ico, d, refresh=False: [Path(d.number)])
    monkeypatch.setattr(pipeline.audit_mod, "extract", lambda ico, paths, refresh=False, allow_scan=False:
                        {"opinion": "bez výhrad"} if paths == [Path("SL119")] else None)
    assert pipeline._find_audit("1", pipeline.DocResult(doc=fs), [fs, rep])["document"] == "SL119"


def test_only_old_auditor_reports_count_as_not_in_registry(monkeypatch):
    """Mlékárna: last auditor's report filed in 2022, statements for 2025 have none."""
    monkeypatch.setattr(pipeline.audit_mod, "extract", lambda *a, **k: None)
    fs = doc("SL38", "účetní závěrka [2025]", [2025], date(2026, 7, 6))
    old = doc("SL33", "zpráva auditora", [], date(2022, 5, 19))
    assert pipeline._find_audit("1", pipeline.DocResult(doc=fs), [fs, old]) == {"not_in_registry": True,
                                                                               "last_report_filed": 2022}


def test_never_borrows_opinion_of_another_year(monkeypatch):
    """Velká Pecka: the newest filing lists an auditor's report; an older year's report must not be used."""
    fs = doc("SL57", "účetní závěrka [2024] , zpráva auditora [2024] 1.5.2024 - 30.4.2025", [2024], date(2026, 2, 18))
    old = doc("SL54", "účetní závěrka [2023] , zpráva auditora [2023]", [2023], date(2025, 3, 1))
    monkeypatch.setattr(pipeline.sl, "download", lambda *a, **k: [Path("old.pdf")])
    monkeypatch.setattr(pipeline.audit_mod, "extract", lambda ico, paths, refresh=False, allow_scan=False:
                        {"opinion": "bez výhrad"} if paths == [Path("old.pdf")] else None)
    assert pipeline._find_audit("1", pipeline.DocResult(doc=fs, files=[Path("new.pdf")]), [fs, old]) is None
