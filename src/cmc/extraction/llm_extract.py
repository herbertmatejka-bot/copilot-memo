"""LLM extraction of financial statements from PDF (plan 3.1, 3.3).

The model only transcribes line items (value, line, page) in the statement's own unit.
Code converts units to tis. Kč, attaches SourceRefs, merges years and never re-extracts
the same PDF (results are cached by content hash + prompt version + model).
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from pypdf import PdfReader, PdfWriter

from cmc import config, llm
from cmc.extraction.fields import BY_NAME, FIELD_NAMES, FIELDS
from cmc.models import FilingDocument, SourceRef, Statement

log = logging.getLogger(__name__)

FieldName = Literal[FIELD_NAMES]  # type: ignore[valid-type]

UNIT_FACTORS = {"Kč": 0.001, "tis. Kč": 1.0, "mil. Kč": 1000.0}
MAX_PAGES_ALL = 40  # text PDFs up to this size are sent whole
MAX_SCAN_PAGES = 100  # scans: send at most this many pages
_STATEMENT_MARKERS = ("aktiva celkem", "pasiva celkem", "rozvaha", "výkaz zisku a ztráty",
                      "tržby z prodeje výrobků", "výsledek hospodaření za účetní období")


# --- Schema for the model (kept flat and simple for structured outputs) ----------------------


class LineItem(BaseModel):
    field: FieldName
    value: float
    line: str | None
    page: int | None


class YearBlock(BaseModel):
    year: int
    period_end: str
    items: list[LineItem]


class ExtractionOutput(BaseModel):
    company_name: str | None
    unit: Literal["Kč", "tis. Kč", "mil. Kč"]
    framework: Literal["cz_gaap", "ifrs", "unknown"]
    consolidated: bool
    abbreviated: bool
    has_income_statement: bool
    years: list[YearBlock]
    notes: str | None


# --- PDF handling ----------------------------------------------------------------------------


@dataclass
class PdfInfo:
    path: Path
    pages: int
    chars_per_page: float
    statement_pages: list[int]  # 0-based pages with >= 2 statement markers (file choice)
    marker_pages: list[int] = field(default_factory=list)  # pages with >= 1 marker (page choice)

    @property
    def is_scan(self) -> bool:
        return self.chars_per_page < 100

    @property
    def score(self) -> tuple:
        """Higher = better file to extract from: has statements in text, then fewer pages."""
        has_both = len(self.statement_pages) >= 2
        return (has_both, self.is_scan is False, -self.pages)


def inspect_pdf(path: Path) -> PdfInfo:
    reader = PdfReader(path)
    n = len(reader.pages)
    chars = 0
    hits: list[int] = []
    marker: list[int] = []
    for i, page in enumerate(reader.pages):
        try:
            text = (page.extract_text() or "").lower()
        except Exception:
            text = ""
        chars += len(text)
        found = sum(m in text for m in _STATEMENT_MARKERS)
        if found >= 1:
            marker.append(i)
        if found >= 2:
            hits.append(i)
    return PdfInfo(path=path, pages=n, chars_per_page=chars / max(n, 1), statement_pages=hits,
                   marker_pages=marker)


def choose_pdf(paths: list[Path]) -> PdfInfo | None:
    infos = []
    for p in paths:
        if p.suffix.lower() != ".pdf":
            continue
        try:
            infos.append(inspect_pdf(p))
        except Exception as exc:
            log.warning("Cannot read %s: %s", p, exc)
    if not infos:
        return None
    with_text = [i for i in infos if len(i.statement_pages) >= 2]
    if with_text:
        return max(with_text, key=lambda i: i.score)
    # an abbreviated balance sheet alone fits on one page (tax-portal form of a micro entity);
    # it still beats a longer text file without any statement page, e.g. the notes
    one_page = [i for i in infos if i.statement_pages and not i.is_scan]
    if one_page:
        return max(one_page, key=lambda i: (len(i.statement_pages), -i.pages))
    # no statement text found anywhere: likely a scan – take the largest scanned file.
    # A one-page file without text is a blank cover (tax-portal PDFs whose data is only in XML).
    scans = [i for i in infos if i.pages > 1]
    return max(scans, key=lambda i: (i.is_scan, i.pages)) if scans else None


def select_pages(info: PdfInfo) -> list[int]:
    """0-based pages to send to the model (plan: big PDFs -> only statement pages)."""
    if info.is_scan:
        return list(range(min(info.pages, MAX_SCAN_PAGES)))
    if info.pages <= MAX_PAGES_ALL or not info.statement_pages:
        return list(range(min(info.pages, MAX_SCAN_PAGES)))
    pages: set[int] = set()
    for p in info.marker_pages or info.statement_pages:
        pages.update(range(max(0, p - 1), min(info.pages, p + 2)))
    return sorted(pages)[:60]


def subset_pdf(path: Path, pages: list[int]) -> bytes:
    reader = PdfReader(path)
    if pages == list(range(len(reader.pages))):
        return path.read_bytes()
    writer = PdfWriter()
    for p in pages:
        writer.add_page(reader.pages[p])
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


# --- Conversion ------------------------------------------------------------------------------


@dataclass
class DocExtraction:
    doc_number: str
    pdf: str
    pages_sent: list[int]  # 1-based pages of the original PDF
    output: ExtractionOutput
    statements: list[Statement] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _parse_date(text: str, year: int) -> date:
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return date(year, 12, 31)


def to_statements(out: ExtractionOutput, pages_sent: list[int], doc_url: str | None) -> list[Statement]:
    """Convert model output to Statements in tis. Kč. Page numbers map back to the original PDF."""
    factor = UNIT_FACTORS[out.unit]
    result = []
    for block in out.years:
        values: dict[str, float] = {}
        sources: dict[str, SourceRef] = {}
        for item in block.items:
            if item.field in values:
                continue  # first occurrence wins; duplicates are model noise
            values[item.field] = round(item.value * factor, 3)
            page = None
            if item.page is not None and 1 <= item.page <= len(pages_sent):
                page = pages_sent[item.page - 1]
            f = BY_NAME[item.field]
            sources[item.field] = SourceRef(kind=f.kind, year=block.year, line=item.line or f.line,
                                            doc_url=doc_url, page=page)
        result.append(Statement(
            year=block.year,
            period_end=_parse_date(block.period_end, block.year),
            unit_original=out.unit,
            abbreviated=out.abbreviated or not out.has_income_statement,
            sources=sources,
            **values,
        ))
    return sorted(result, key=lambda s: s.year, reverse=True)


# --- Main entry points -----------------------------------------------------------------------


def _fields_block() -> str:
    return "\n".join(f"- `{f.name}`: {f.label}" for f in FIELDS)


def build_prompt() -> str:
    return llm.load_prompt("extract_statements").replace("{fields}", _fields_block())


def extract_document(ico: str, doc: FilingDocument, paths: list[Path], *,
                     refresh: bool = False) -> DocExtraction | None:
    info = choose_pdf(paths)
    if info is None:
        return None
    pages = select_pages(info)
    pdf_bytes = subset_pdf(info.path, pages)
    prompt = build_prompt()
    key = hashlib.sha256(pdf_bytes + prompt.encode() + config.model_name().encode()).hexdigest()[:16]
    cache = config.company_cache_dir(ico) / "extraction" / f"raw_{key}.json"
    if cache.exists() and not refresh:
        out = ExtractionOutput.model_validate_json(cache.read_text(encoding="utf-8"))
    else:
        data = llm.call_structured(prompt, ExtractionOutput, pdf_bytes=pdf_bytes,
                                   label=f"extract {ico} {doc.number}")
        out = ExtractionOutput.model_validate(data)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(out.model_dump_json(indent=1), encoding="utf-8")
    pages_1 = [p + 1 for p in pages]
    ext = DocExtraction(doc_number=doc.number, pdf=info.path.name, pages_sent=pages_1, output=out)
    ext.statements = to_statements(out, pages_1, doc_url=doc.detail_url)
    if out.framework == "ifrs":
        ext.warnings.append(f"{doc.number}: výkazy podle IFRS – mimo rozsah nástroje, hodnoty jen orientační")
    if out.consolidated:
        ext.warnings.append(f"{doc.number}: přepsány konsolidované výkazy (individuální v dokumentu nejsou)")
    if out.notes:
        ext.warnings.append(f"{doc.number}: {out.notes}")
    return ext


_KEY_FIELDS = ("total_assets", "equity", "net_profit", "revenue_products_services")


def merge_years(extractions: list[DocExtraction]) -> tuple[list[Statement], list[str]]:
    """Merge statements from several documents; newer documents win (plan 3.3).

    `extractions` must be ordered newest document first.
    """
    merged: dict[int, Statement] = {}
    origin: dict[int, str] = {}
    warnings: list[str] = []
    for ext in extractions:
        for s in ext.statements:
            if s.year not in merged:
                merged[s.year] = s
                origin[s.year] = ext.doc_number
                continue
            kept = merged[s.year]
            diffs = [f for f in _KEY_FIELDS
                     if getattr(kept, f) is not None and getattr(s, f) is not None
                     and abs(getattr(kept, f) - getattr(s, f)) > max(1.0, 0.005 * abs(getattr(kept, f)))]
            if diffs:
                warnings.append(f"Rok {s.year}: {', '.join(diffs)} se liší mezi {origin[s.year]} a "
                                f"{ext.doc_number}; použita novější listina {origin[s.year]}")
            # fill gaps from the older document (e.g. newer doc lacks prior-year VZZ)
            filled = {f: getattr(s, f) for f in FIELD_NAMES
                      if getattr(kept, f) is None and getattr(s, f) is not None}
            if filled:
                sources = dict(kept.sources) | {f: s.sources[f] for f in filled if f in s.sources}
                merged[s.year] = kept.model_copy(update=filled | {"sources": sources})
    return [merged[y] for y in sorted(merged, reverse=True)], warnings


def save_statements(ico: str, statements: list[Statement]) -> list[Path]:
    out = []
    for s in statements:
        path = config.company_cache_dir(ico) / f"extraction_{s.year}.json"
        path.write_text(s.model_dump_json(indent=1), encoding="utf-8")
        out.append(path)
    return out
