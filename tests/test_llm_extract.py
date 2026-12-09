from cmc.extraction import llm_extract as lx


def output(unit="Kč", years=None, **kw):
    years = years or [
        {"year": 2024, "period_end": "2024-12-31", "items": [
            {"field": "total_assets", "value": 1_234_000, "line": "AKTIVA CELKEM", "page": 2},
            {"field": "net_profit", "value": -5_500, "line": None, "page": 9},
        ]},
        {"year": 2023, "period_end": "2023-12-31", "items": [
            {"field": "total_assets", "value": 1_000_000, "line": "AKTIVA CELKEM", "page": 2}]},
    ]
    base = dict(company_name="X", unit=unit, framework="cz_gaap", consolidated=False, abbreviated=False,
                has_income_statement=True, years=years, notes=None)
    return lx.ExtractionOutput.model_validate(base | kw)


def test_unit_conversion_kc_to_thousands():
    s24, s23 = lx.to_statements(output("Kč"), pages_sent=[10, 11, 12], doc_url="u")
    assert s24.total_assets == 1234.0 and s24.net_profit == -5.5
    assert s23.total_assets == 1000.0
    assert s24.unit_original == "Kč"


def test_unit_conversion_millions():
    s24, _ = lx.to_statements(output("mil. Kč"), pages_sent=[1, 2], doc_url=None)
    assert s24.total_assets == 1_234_000_000.0


def test_page_maps_back_to_original_and_out_of_range_is_none():
    s24, _ = lx.to_statements(output(), pages_sent=[10, 11, 12], doc_url="u")
    assert s24.sources["total_assets"].page == 11
    assert s24.sources["net_profit"].page is None  # page 9 was not sent
    assert s24.sources["net_profit"].line == "***"  # default line from the catalogue
    assert s24.sources["total_assets"].kind == "rozvaha" and s24.sources["net_profit"].kind == "vzz"


def test_missing_items_are_none_and_abbreviated_flag():
    s24, _ = lx.to_statements(output(has_income_statement=False), pages_sent=[1, 2], doc_url=None)
    assert s24.equity is None and s24.revenue_goods is None
    assert s24.abbreviated


def _ext(number, years_values):
    years = [{"year": y, "period_end": f"{y}-12-31",
              "items": [{"field": k, "value": v, "line": None, "page": 1} for k, v in vals.items()]}
             for y, vals in years_values.items()]
    out = output("tis. Kč", years=years)
    return lx.DocExtraction(doc_number=number, pdf="p", pages_sent=[1], output=out,
                            statements=lx.to_statements(out, [1], None))


def test_merge_newer_wins_and_warns_and_fills_gaps():
    newer = _ext("SL2", {2024: {"total_assets": 100}, 2023: {"total_assets": 90}})
    older = _ext("SL1", {2023: {"total_assets": 80, "equity": 30}, 2022: {"total_assets": 70}})
    stmts, warns = lx.merge_years([newer, older])
    assert [s.year for s in stmts] == [2024, 2023, 2022]
    s23 = stmts[1]
    assert s23.total_assets == 90  # newer document wins
    assert s23.equity == 30  # gap filled from the older document
    assert len(warns) == 1 and "2023" in warns[0] and "SL2" in warns[0]


def test_choose_pdf_prefers_one_statement_page_over_notes(monkeypatch, tmp_path):
    """Tax-portal PDF with only an abbreviated balance sheet (1 statement page) beats a longer
    text PDF of notes with no statement page at all (Medicalc 2023/2024)."""
    form, notes = tmp_path / "UZ-1.pdf", tmp_path / "priloha.pdf"
    infos = {form: lx.PdfInfo(form, 2, 700, [0], [0, 1]), notes: lx.PdfInfo(notes, 4, 1250, [], [])}
    monkeypatch.setattr(lx, "inspect_pdf", lambda p: infos[p])
    assert lx.choose_pdf([notes, form]).path == form


def test_choose_pdf_scan_fallback_unchanged(monkeypatch, tmp_path):
    scan, cover = tmp_path / "scan.pdf", tmp_path / "cover.pdf"
    infos = {scan: lx.PdfInfo(scan, 8, 5, [], []), cover: lx.PdfInfo(cover, 1, 0, [], [])}
    monkeypatch.setattr(lx, "inspect_pdf", lambda p: infos[p])
    assert lx.choose_pdf([cover, scan]).path == scan
