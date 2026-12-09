"""Demo mode: snapshot round trip and hard guards against LLM / network calls."""
import json
from datetime import date

import pytest

from cmc import demo, http, llm
from cmc.extraction.checks import CheckReport
from cmc.models import CompanyProfile, FilingDocument, IsirResult, LoanRequest, Statement
from cmc.pipeline import DataResult, DocResult, analyze


def make_data() -> DataResult:
    s = Statement(year=2024, period_end=date(2024, 12, 31), unit_original="tis. Kč", abbreviated=False,
                  revenue_products_services=9000, operating_profit=800, depreciation=200, total_assets=8000,
                  equity=2500, liabilities=5000, net_profit=500, income_tax=100, interest_expense=100)
    doc = FilingDocument(number="SL1", doc_type="účetní závěrka [2024]", years=[2024],
                         received_on=date(2025, 6, 1), detail_url="https://example/u", is_financial=True)
    return DataResult(
        ico="27082440",
        profile=CompanyProfile(ico="27082440", name="Firma a.s.", legal_form="a.s.", founded=date(2003, 8, 26),
                               address="Praha", nace_primary="47910"),
        isir=IsirResult(status="none"), all_documents=[doc],
        docs=[DocResult(doc=doc, error="žádné čitelné PDF", ground_truth={2024: s})],
        statements=[s], checks=[CheckReport(year=2024, passed=True)], warnings=["w"], audit={"opinion": "bez výhrad"},
    )


def test_snapshot_round_trip(tmp_path):
    data = make_data()
    run = tmp_path / "runs" / "20261208-120000"
    run.mkdir(parents=True)
    (run / "memo.md").write_text("# Memo", encoding="utf-8")
    (run / "validation.json").write_text(json.dumps({"numbers": 3, "verified": 3}), encoding="utf-8")
    (run / "run_meta.json").write_text(json.dumps({"loan": {"amount": 5000, "years": 5, "rate_pct": 6.5},
                                                   "model": "m", "grade": "A"}), encoding="utf-8")
    root = tmp_path / "demo"
    demo.save(data, run, root=root)

    loaded = demo.load_snapshot("27082440", root=root)
    assert loaded.profile == data.profile and loaded.statements == data.statements
    assert loaded.docs[0].ground_truth[2024] == data.statements[0] and loaded.docs[0].error == data.docs[0].error
    assert loaded.checks == data.checks and loaded.audit == data.audit and loaded.all_documents == data.all_documents
    loan = LoanRequest(amount=5000, purpose="x", years=5, rate_pct=6.5)
    assert analyze(loaded, loan).model_dump() == analyze(data, loan).model_dump()

    memo = demo.load_memo("27082440", root=root)
    assert memo.markdown == "# Memo" and memo.validation["verified"] == 3 and memo.docx is None
    assert memo.meta["loan"]["amount"] == 5000 and memo.meta["generated_at"] == "20261208-120000"
    assert demo.available(root=root) == [{"ico": "27082440", "name": "Firma a.s.", "has_memo": True}]
    assert demo.load_snapshot("12345678", root=root) is None


def test_demo_mode_blocks_llm_and_network(monkeypatch):
    monkeypatch.setenv("CMC_DEMO", "1")
    monkeypatch.setattr(llm, "_client", None)
    with pytest.raises(llm.LLMError):
        llm.client()
    with pytest.raises(http.FetchError):
        http.request("GET", "https://ares.gov.cz/")


def test_snapshot_keeps_run_history(tmp_path):
    runs = [{"id": "20261209-145502", "summary": {"Cena ($)": 0.33}, "calls": [{"label": "extract x"}]}]
    demo.save(make_data(), None, root=tmp_path, runs=runs)
    assert demo.load_runs("27082440", root=tmp_path) == runs
    assert demo.load_runs("12345678", root=tmp_path) == []
