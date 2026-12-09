"""Data schemas shared across the pipeline (see docs/IMPLEMENTATION_PLAN.md, ch. 2).

All money amounts are in thousands of CZK (tis. Kč). None means "not reported / not available".
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class SourceRef(BaseModel):
    kind: Literal["rozvaha", "vzz", "ares", "isir", "mpo", "calc", "input", "text"]
    year: int | None = None
    line: str | None = None  # e.g. "C.II", "03", "E"
    doc_url: str | None = None
    page: int | None = None


class CompanyProfile(BaseModel):
    ico: str
    name: str
    legal_form: str
    founded: date | None = None
    address: str
    nace: list[str] = Field(default_factory=list)
    nace_primary: str | None = None  # převažující činnost (ARES/RES), used for benchmarks
    statutory: list[str] = Field(default_factory=list)  # "jméno – funkce"
    status: str | None = None  # e.g. "AKTIVNI" (from the commercial register)


class Statement(BaseModel):
    """One fiscal year, values in tis. Kč, None = not reported."""

    year: int
    period_end: date
    unit_original: str
    abbreviated: bool
    # Balance sheet – assets
    total_assets: float | None = None
    fixed_assets: float | None = None
    current_assets: float | None = None
    inventories: float | None = None
    receivables: float | None = None
    short_term_receivables: float | None = None
    trade_receivables: float | None = None
    short_term_fin_assets: float | None = None
    cash: float | None = None
    # Balance sheet – liabilities and equity
    total_liabilities_equity: float | None = None
    equity: float | None = None
    retained_earnings: float | None = None
    profit_current: float | None = None
    provisions: float | None = None
    liabilities: float | None = None
    long_term_liabilities: float | None = None
    short_term_liabilities: float | None = None
    bank_loans_long: float | None = None
    bank_loans_short: float | None = None
    bonds: float | None = None
    trade_payables: float | None = None
    # Income statement (nature-of-expense format)
    revenue_products_services: float | None = None
    revenue_goods: float | None = None
    cogs_material: float | None = None
    personnel_costs: float | None = None
    depreciation: float | None = None
    operating_profit: float | None = None
    interest_expense: float | None = None
    profit_before_tax: float | None = None
    income_tax: float | None = None
    net_profit: float | None = None
    total_revenues: float | None = None
    sources: dict[str, SourceRef] = Field(default_factory=dict)
    extraction_confidence: dict[str, float] = Field(default_factory=dict)


class Metric(BaseModel):
    name: str
    value: float | None
    unit: Literal["tis. Kč", "%", "x", "dny", "index"]
    year: int
    formula: str
    inputs: list[SourceRef]
    benchmark: float | None = None
    vs_benchmark: Literal["above", "within", "below"] | None = None


class Signal(BaseModel):
    code: str
    severity: Literal["high", "medium", "low"]
    status: Literal["triggered", "ok", "unknown"]
    evidence: str
    sources: list[SourceRef]


class LoanRequest(BaseModel):
    amount: float  # tis. Kč
    purpose: str
    years: int
    rate_pct: float


class AnalysisResult(BaseModel):
    profile: CompanyProfile
    statements: list[Statement]
    metrics: list[Metric]
    signals: list[Signal]
    in05: float | None
    grade: Literal["A", "B", "C", "D", "E"]
    score_points: int
    grade_note: str | None = None  # why the grade differs from the points (floor rule)
    covenants: list[str]
    sensitivity: dict[str, float | None]
    data_warnings: list[str]


# --- Data-source records (phase 1) ---------------------------------------------------------


class FilingFile(BaseModel):
    """One file attached to a Sbírka listin document (PDF, or XML from the tax portal)."""

    name: str
    size_kb: int | None = None
    pages: int | None = None
    # Download links on or.justice.cz are session-bound and expire, so this is only valid
    # right after the detail page was loaded. Use sbirka_listin.download() instead.
    url: str


class FilingDocument(BaseModel):
    """One document in Sbírka listin (or.justice.cz)."""

    number: str  # e.g. "C 140217/SL17/KSBR"
    doc_type: str  # e.g. "účetní závěrka [2023]"
    years: list[int] = Field(default_factory=list)  # fiscal years the document covers
    created_on: date | None = None  # Vznik listiny
    received_on: date | None = None  # Došlo na soud
    filed_on: date | None = None  # Založeno do Sbírky listin
    detail_url: str
    is_financial: bool = False  # účetní závěrka / výroční zpráva
    files: list[FilingFile] = Field(default_factory=list)


class InsolvencyProceeding(BaseModel):
    file_number: str  # spisová značka, e.g. "KSPH 38 INS 1234/2024"
    status: str | None = None
    started: date | None = None
    ended: date | None = None
    url: str | None = None


class IsirResult(BaseModel):
    status: Literal["none", "found", "unknown"]
    proceedings: list[InsolvencyProceeding] = Field(default_factory=list)
    checked_at: str | None = None  # ISO timestamp
    note: str | None = None
