"""Memo generation offline: fake LLM, real facts/tables/validator/DOCX."""
from datetime import date

import pytest
from docx import Document

from cmc import llm, pipeline
from cmc.extraction.checks import check_statement
from cmc.memo import generate
from cmc.models import CompanyProfile, IsirResult, LoanRequest

from test_analytics import stmt  # noqa: E402  (shared hand-computed fixture)

LOAN = LoanRequest(amount=5000, purpose="provozní úvěr", years=5, rate_pct=6.5)


@pytest.fixture
def analysis():
    stmts = [stmt(2025), stmt(2024, revenue_products_services=7200, revenue_goods=800)]
    data = pipeline.DataResult(
        ico="05516269",
        profile=CompanyProfile(ico="05516269", name="Test s.r.o.", legal_form="s.r.o.", founded=date(2010, 1, 1),
                               address="Praha", nace_primary="28920", statutory=["Jan Novák – jednatel"]),
        isir=IsirResult(status="none"), statements=stmts, checks=[check_statement(s) for s in stmts])
    return pipeline.analyze(data, LOAN), data


def test_facts_are_preformatted(analysis):
    a, data = analysis
    f = generate.facts(a, data, LOAN)
    assert f["metrics"]["revenue"][0]["display"] == "10 000 tis. Kč"
    assert f["metrics"]["ebitda_margin"][0]["display"] == "10,0 %"
    assert f["metrics"]["net_debt_ebitda"][0]["display"] == "2,00x"
    assert f["metrics"]["revenue_growth"][1]["display"] is None  # no 2023 statement
    assert f["metrics"]["revenue_growth"][1]["missing_reason"] == "chybí tržby předchozího roku"
    assert f["loan"]["annuity_annual"]["display"] == "1 174 tis. Kč"
    assert "| Tržby | 10 000 tis. Kč | 8 000 tis. Kč | — |" in generate.metrics_table(f)


def test_generate_validates_regenerates_and_exports(analysis, monkeypatch, tmp_path):
    a, data = analysis
    calls = []

    def fake_call_text(prompt, *, label="text", system=None):
        calls.append(label)
        if label == "memo financials":
            return "Tržby vzrostly na 12 345 tis. Kč [Výpočet: Tržby]."  # planted number
        if label == "memo financials (oprava)":
            return "Tržby vzrostly na 99 999 tis. Kč [Výpočet: Tržby]."  # still wrong -> highlight
        if label == "memo loan":
            return "Roční splátka činí 1 174 tis. Kč [Výpočet: Roční anuita]."
        return "Text bez čísel."

    monkeypatch.setattr(llm, "call_text", fake_call_text)
    llm.reset_usage()
    memo = generate.generate(a, data, LOAN, out_dir=tmp_path)
    assert calls[-1] == "memo summary"  # summary generated last
    assert "memo financials (oprava)" in calls and "memo loan (oprava)" not in calls
    assert "==99 999== tis. Kč" in memo.markdown
    assert memo.validation["unverified"] == 1 and memo.validation["verified"] == 1
    md = memo.markdown
    assert md.index("## 1. Shrnutí") < md.index("## 2. Profil") < md.index("## 8. Zdroje")
    assert "Neověřená čísla v textu" in md and "NÁVRH – vygenerováno AI" in md
    for name in ("memo.md", "memo.docx", "validation.json", "metrics.json", "run_meta.json"):
        assert (tmp_path / name).exists(), name
    doc = Document(tmp_path / "memo.docx")
    highlighted = [r.text for p in doc.paragraphs for r in p.runs if r.font.highlight_color]
    assert highlighted == ["99 999"]
    assert "NÁVRH" in doc.sections[0].header.paragraphs[0].text
    assert len(doc.tables) == 3


def test_analyst_correction_changes_analysis_and_source_tag(analysis):
    from cmc import format as fmt
    a, data = analysis
    corrected = pipeline.apply_corrections(data, {(2025, "operating_profit"): -2000.0})
    s = corrected.statements[0]
    assert s.operating_profit == -2000.0 and s.sources["operating_profit"].kind == "input"
    assert fmt.statement_tag(s, "operating_profit") == "[Vstup analytika]"
    a2 = pipeline.analyze(corrected, LOAN)
    assert {x.code: x.status for x in a2.signals}["negative_ebitda"] == "triggered"
    assert any("Ručně opraveno" in w for w in a2.data_warnings)
    assert data.statements[0].operating_profit == 800  # original untouched
