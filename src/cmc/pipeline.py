"""Pipeline orchestration shared by the CLI, scripts and the Streamlit app.

Phase 1+2: gather() = ARES + ISIR + Sbírka listin + statement extraction + identity checks.
Analysis and memo generation are added in later phases.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

from cmc import config, llm
from cmc.extraction import checks, llm_extract, xml_statements
from cmc.extraction.checks import CheckReport
from cmc.models import CompanyProfile, FilingDocument, IsirResult, Statement
from cmc.sources import ares, isir, sbirka_listin as sl

log = logging.getLogger(__name__)

Progress = Callable[[str], None]


@dataclass
class DocResult:
    doc: FilingDocument
    files: list[Path] = field(default_factory=list)
    extraction: llm_extract.DocExtraction | None = None
    ground_truth: dict[int, Statement] = field(default_factory=dict)  # from XML in the same filing
    error: str | None = None


@dataclass
class DataResult:
    ico: str
    profile: CompanyProfile | None = None
    isir: IsirResult | None = None
    all_documents: list[FilingDocument] = field(default_factory=list)
    docs: list[DocResult] = field(default_factory=list)
    statements: list[Statement] = field(default_factory=list)
    checks: list[CheckReport] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _noop(_: str) -> None:
    pass


def manual_document(ico: str, name: str, content: bytes) -> tuple[FilingDocument, Path]:
    """Store an uploaded PDF in the cache and describe it as a pseudo filing."""
    digest = hashlib.sha256(content).hexdigest()[:10]
    target = config.company_cache_dir(ico) / "manual" / f"{digest}_{Path(name).name}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    doc = FilingDocument(number=f"Ruční nahrání: {Path(name).name}",
                         doc_type="účetní závěrka (nahráno ručně)", detail_url=f"upload://{target.name}",
                         is_financial=True, filed_on=date.today())
    return doc, target


def _xml_ground_truth(paths: list[Path]) -> dict[int, Statement]:
    for p in paths:
        if p.suffix.lower() == ".xml":
            parsed = xml_statements.parse_file(p)
            if parsed:
                return {s.year: s for s in parsed}
    return {}


def gather(ico: str, *, years: int = 3, uploads: list[tuple[str, bytes]] | None = None,
           use_registry: bool = True, extract: bool = True, progress: Progress = _noop) -> DataResult:
    """Collect everything known about a company. Never raises for source failures."""
    ico = ares.normalize_ico(ico)
    res = DataResult(ico=ico)
    if not ares.is_valid_ico(ico):
        res.errors.append(f"Neplatné IČO: {ico!r} (8 číslic s kontrolní číslicí)")
        return res

    progress("ARES: profil firmy")
    try:
        res.profile = ares.get_profile(ico)
    except Exception as exc:
        res.errors.append(f"ARES: {exc}")
        return res

    progress("ISIR: insolvenční rejstřík")
    res.isir = isir.check(ico)
    if res.isir.status == "unknown":
        res.warnings.append(f"ISIR se nepodařilo ověřit: {res.isir.note}")

    pairs: list[tuple[FilingDocument, list[Path]]] = []
    for name, content in uploads or []:
        doc, path = manual_document(ico, name, content)
        pairs.append((doc, [path]))

    if use_registry:
        progress("Sbírka listin: seznam listin")
        try:
            res.all_documents = sl.list_documents(ico)
            picked = sl.pick_financial_statements(res.all_documents, years=years)
            if not picked:
                res.warnings.append("Ve Sbírce listin nebyla nalezena žádná účetní závěrka")
            for doc in picked:
                progress(f"Sbírka listin: stahuji {doc.number}")
                try:
                    pairs.append((doc, sl.download(ico, doc)))
                except Exception as exc:
                    res.docs.append(DocResult(doc=doc, error=f"stažení selhalo: {exc}"))
        except Exception as exc:
            res.errors.append(f"Sbírka listin nedostupná: {exc}. Nahrajte závěrku ručně jako PDF.")

    exts = []
    for doc, paths in pairs:
        dr = DocResult(doc=doc, files=paths, ground_truth=_xml_ground_truth(paths))
        if extract:
            progress(f"Extrakce výkazů (AI): {doc.number}")
            try:
                dr.extraction = llm_extract.extract_document(ico, doc, paths)
                if dr.extraction is None:
                    kinds = sorted({p.suffix.lower() for p in paths})
                    if kinds == [".xhtml"]:
                        dr.error = ("pouze formát ESEF (XHTML) – výkazy kotovaných firem podle IFRS, "
                                    "mimo rozsah nástroje; čísla se nevytěžují")
                    else:
                        dr.error = f"žádné čitelné PDF (soubory: {', '.join(kinds) or '—'})"
                else:
                    exts.append(dr.extraction)
                    res.warnings += dr.extraction.warnings
            except Exception as exc:
                dr.error = f"extrakce selhala: {type(exc).__name__}: {str(exc)[:200]}"
        res.docs.append(dr)

    # manual uploads are the analyst's choice: they go first and win year conflicts
    exts.sort(key=lambda e: not e.doc_number.startswith("Ruční"))
    res.statements, merge_warnings = llm_extract.merge_years(exts)
    res.warnings += merge_warnings
    res.checks = [checks.check_statement(s) for s in res.statements]
    if res.statements:
        llm_extract.save_statements(ico, res.statements)
    progress("Hotovo")
    return res


def usage_summary() -> dict:
    return llm.usage.summary()
