"""Pipeline orchestration shared by the CLI, scripts and the Streamlit app.

Phase 1+2: gather() = ARES + ISIR + Sbírka listin + statement extraction + identity checks.
Analysis and memo generation are added in later phases.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from cmc import config, llm
from cmc.extraction import audit as audit_mod, checks, llm_extract, xml_statements
from cmc.extraction.checks import CheckReport
from cmc.analytics import benchmarks, covenants, debt_service, in05, metrics, scorecard, signals
from cmc.models import (AnalysisResult, CompanyProfile, FilingDocument, IsirResult, LoanRequest,
                        Statement)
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
    audit: dict | None = None  # auditor's opinion of the newest filing (None = not found / not run)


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


def _has_audit_report(doc: FilingDocument) -> bool:
    return "auditor" in doc.doc_type.lower()


def _find_audit(ico: str, newest: DocResult, documents: list[FilingDocument], *,
                refresh: bool = False) -> dict | None:
    """Auditor's opinion for the newest statements: in their own filing, else in a separate
    'zpráva auditora' filing for the same year. {"not_in_registry": True} when Sbírka listin holds
    no auditor's report at all (smaller entities need no statutory audit)."""
    found = audit_mod.extract(ico, newest.files, refresh=refresh, allow_scan=_has_audit_report(newest.doc))
    if found or _has_audit_report(newest.doc):
        return found  # the newest filing holds the report: never borrow another year's opinion
    year = max(newest.doc.years) if newest.doc.years else None
    since = (newest.doc.filed_on or date.min) - timedelta(days=400)  # undated reports: filed around then

    def recent(d: FilingDocument) -> bool:
        # a fiscal year 2024/2025 is year 2025 in the statements but [2024] in Sbírka listin
        if d.years and year:
            return year in d.years or (year - 1 in d.years and (d.filed_on or date.min) >= since)
        return (d.filed_on or date.min) >= since

    reports = [d for d in documents if _has_audit_report(d) and d.number != newest.doc.number and recent(d)]
    for doc in sorted(reports, key=lambda d: d.filed_on or date.min, reverse=True)[:1]:
        found = audit_mod.extract(ico, sl.download(ico, doc, refresh=refresh), refresh=refresh, allow_scan=True)
        if found:
            return found | {"document": doc.number}
    if not reports and not _has_audit_report(newest.doc):
        older = [d.filed_on.year for d in documents if _has_audit_report(d) and d.filed_on]
        return {"not_in_registry": True, "last_report_filed": max(older) if older else None}
    return None


def gather(ico: str, *, years: int = 3, uploads: list[tuple[str, bytes]] | None = None,
           use_registry: bool = True, extract: bool = True, refresh: bool = False,
           progress: Progress = _noop) -> DataResult:
    """Collect everything known about a company. Never raises for source failures."""
    ico = ares.normalize_ico(ico)
    res = DataResult(ico=ico)
    if not ares.is_valid_ico(ico):
        res.errors.append(f"Neplatné IČO: {ico!r} (8 číslic s kontrolní číslicí)")
        return res

    progress("ARES: profil firmy")
    try:
        res.profile = ares.get_profile(ico, refresh=refresh)
    except Exception as exc:
        res.errors.append(f"ARES: {exc}")
        return res

    progress("ISIR: insolvenční rejstřík")
    res.isir = isir.check(ico, refresh=refresh)
    if res.isir.status == "unknown":
        res.warnings.append(f"ISIR se nepodařilo ověřit: {res.isir.note}")

    pairs: list[tuple[FilingDocument, list[Path]]] = []
    for name, content in uploads or []:
        doc, path = manual_document(ico, name, content)
        pairs.append((doc, [path]))

    if use_registry:
        progress("Sbírka listin: seznam listin")
        try:
            res.all_documents = sl.list_documents(ico, refresh=refresh)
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
                elif dr.extraction.output.framework == "ifrs":
                    dr.error = ("výkazy podle IFRS – mimo rozsah nástroje (český standard, vyhláška 500/2002 Sb.); "
                                "čísla se do analýzy nepřebírají")
                else:
                    exts.append(dr.extraction)
                    res.warnings += dr.extraction.warnings
            except Exception as exc:
                dr.error = f"extrakce selhala: {type(exc).__name__}: {str(exc)[:200]}"
        res.docs.append(dr)

    if extract:
        newest = next((dr for dr in res.docs if dr.extraction and dr.extraction in exts), None)
        if newest is not None:
            progress("Výrok auditora (AI)")
            try:
                res.audit = _find_audit(ico, newest, res.all_documents, refresh=refresh)
            except Exception as exc:
                if not config.demo_mode():  # demo snapshots: an uncached call is blocked on purpose
                    res.warnings.append(f"Výrok auditora se nepodařilo zjistit: {type(exc).__name__}")

    # manual uploads are the analyst's choice: they go first and win year conflicts
    exts.sort(key=lambda e: not e.doc_number.startswith("Ruční"))
    res.statements, merge_warnings = llm_extract.merge_years(exts)
    res.warnings += merge_warnings
    res.checks = [checks.check_statement(s) for s in res.statements]
    if res.statements:
        llm_extract.save_statements(ico, res.statements)
    progress("Hotovo")
    return res


def apply_corrections(data: DataResult, edits: dict[tuple[int, str], float | None]) -> DataResult:
    """Analyst's manual corrections {(year, field): value}; source becomes [Vstup analytika]."""
    from cmc.models import SourceRef
    stmts = []
    for s in data.statements:
        upd = {f: v for (y, f), v in edits.items() if y == s.year}
        if upd:
            sources = dict(s.sources) | {f: SourceRef(kind="input", year=s.year) for f in upd}
            s = s.model_copy(update=upd | {"sources": sources})
        stmts.append(s)
    new = DataResult(**{**data.__dict__})
    new.statements = stmts
    new.checks = [checks.check_statement(s) for s in stmts]
    new.warnings = list(data.warnings) + [f"Ručně opraveno analytikem: {y} {f}" for (y, f) in edits]
    return new


def analyze(data: DataResult, loan: LoanRequest, *, nace2: str | None = None,
            audit: dict | None = None) -> AnalysisResult | None:
    """Phase 3: metrics, IN05, debt service, benchmarks, signals, grade. None if no statements."""
    if data.profile is None or not data.statements:
        return None
    stmts = sorted(data.statements, key=lambda s: s.year, reverse=True)
    last = stmts[0]
    nace2 = nace2 or (data.profile.nace_primary or "")[:2] or None
    ms = metrics.compute_metrics(stmts)
    in05_by_year = [in05.compute(s) for s in stmts]
    ds_metrics, sensitivity = debt_service.analyze(last, loan)
    all_metrics = benchmarks.apply(ms + in05_by_year + ds_metrics, nace2)
    in05_last = in05_by_year[0]
    sigs = signals.evaluate(statements=stmts, metrics=all_metrics, in05=in05_last,
                            dscr=sensitivity["dscr_base"], dscr_conservative=sensitivity["dscr_conservative"],
                            profile=data.profile, isir=data.isir,
                            documents=data.all_documents, checks=data.checks, audit=audit or data.audit)
    points, grade, breakdown = scorecard.score(in05_last.value, sigs)
    floor = breakdown.get("floor")
    grade_note = (f"stupeň zvýšen na {grade}: schopnost splácet (DSCR) nelze z výkazů ověřit, "
                  "bez ní nelze doporučit prosté schválení") if floor and grade == floor[0] else None
    nd_e = metrics.get(all_metrics, "net_debt_ebitda", last.year)
    warnings = list(data.warnings)
    for c in data.checks:
        warnings += [f"{c.year}: {f}" for f in c.failures]
    unknown = [signals.LABELS[s.code] for s in sigs if s.status == "unknown"]
    if unknown:
        warnings.append(f"Neověřené signály ({len(unknown)}): " + ", ".join(unknown))
    if last.period_end and (last.period_end.month, last.period_end.day) != (12, 31):
        pe = last.period_end
        warnings.append(f"Hospodářský rok: poslední období končí {pe.day}. {pe.month}. {pe.year}. Roky v tabulkách "
                        f"jsou označeny podle konce období ({last.year}); Sbírka listin vede tutéž závěrku "
                        f"pod rokem začátku období ({last.year - 1}). Jde o tutéž závěrku, ne o chybějící data.")
    if last.abbreviated:
        if metrics.revenue(last) is None and last.operating_profit is None:
            warnings.append(f"Výkazy za rok {last.year} jsou ve zkráceném rozsahu bez VZZ – "
                            "ukazatele z VZZ nejsou k dispozici")
        else:
            warnings.append(f"Rozvaha za rok {last.year} je ve zkráceném rozsahu (např. bankovní úvěry nebo "
                            "obchodní pohledávky nejsou rozepsány); VZZ je k dispozici")
    if not nace2:
        warnings.append("Převažující NACE není známo – srovnání s oborem nedostupné")
    return AnalysisResult(
        profile=data.profile, statements=stmts, metrics=all_metrics, signals=sigs,
        in05=in05_last.value, grade=grade, score_points=points, grade_note=grade_note,
        covenants=covenants.propose(nd_e.value if nd_e else None, repayment_unverified=grade_note is not None),
        sensitivity=sensitivity, data_warnings=warnings,
    )


def usage_summary() -> dict:
    return llm.usage.summary()
