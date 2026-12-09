"""Auditor's opinion and going-concern note (plan 3.4): one cheap LLM call on the pages that
mention the auditor's report. Returns None when no text PDF mentions an auditor (e.g. small
companies without statutory audit, or scans) – the signal then stays "unknown"."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from pypdf import PdfReader

from cmc import config, llm
from cmc.extraction.llm_extract import subset_pdf

log = logging.getLogger(__name__)
MARKERS = ("zpráva nezávislého auditora", "výrok auditora", "výrok s výhradou", "výrok bez výhrad",
           "nepřetržitého trvání", "going concern", "independent auditor")


class AuditOutput(BaseModel):
    audit_report_found: bool
    opinion: Literal["bez výhrad", "s výhradou", "záporný", "odmítnutí", "nenalezeno"]
    going_concern: bool
    quote: str | None
    page: int | None


def find_audit_pages(path: Path, limit: int = 8) -> list[int]:
    try:
        reader = PdfReader(path)
    except Exception:
        return []
    hits = []
    for i, page in enumerate(reader.pages):
        try:
            text = (page.extract_text() or "").lower()
        except Exception:
            continue
        if any(m in text for m in MARKERS):
            hits.append(i)
    pages: list[int] = []
    for h in hits:
        for p in (h, h + 1):
            if p < len(reader.pages) and p not in pages:
                pages.append(p)
    return sorted(pages)[:limit]


def _blank_pages(path: Path) -> list[int]:
    try:
        reader = PdfReader(path)
    except Exception:
        return []
    out = []
    for i, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if len(text.strip()) < 100:
            out.append(i)
    return out


def find_other_scan_pages(path: Path, edge: int = 6, limit: int = 60) -> list[int]:
    """Scanned pages in the middle of the file (a fully scanned annual report), after the edges failed."""
    blank = _blank_pages(path)
    return [p for p in blank if p not in set(blank[:edge] + blank[-edge:])][:limit]


def find_scan_pages(path: Path, edge: int = 6) -> list[int]:
    """Pages without a text layer at the start and end of the file. An auditor's report is often a
    scanned signed document bound before or after the (text) statements."""
    try:
        reader = PdfReader(path)
    except Exception:
        return []
    blank = []
    for i, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if len(text.strip()) < 100:
            blank.append(i)
    return sorted(set(blank[:edge] + blank[-edge:]))


def _best(paths: list[Path], finder) -> tuple[Path, list[int]] | None:
    best = None
    for p in paths:
        if p.suffix.lower() == ".pdf":
            pages = finder(p)
            if pages and (best is None or len(pages) > len(best[1])):
                best = (p, pages)
    return best


def _ask(ico: str, path: Path, pages: list[int], refresh: bool) -> dict | None:
    pdf = subset_pdf(path, pages)
    prompt = llm.load_prompt("extract_audit_notes")
    key = hashlib.sha256(pdf + prompt.encode() + config.model_name().encode()).hexdigest()[:16]
    cache = config.company_cache_dir(ico) / "extraction" / f"audit_{key}.json"
    if cache.exists() and not refresh:
        out = AuditOutput.model_validate_json(cache.read_text(encoding="utf-8"))
    else:
        out = AuditOutput.model_validate(llm.call_structured(prompt, AuditOutput, pdf_bytes=pdf,
                                                             label=f"audit {ico}"))
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(out.model_dump_json(indent=1), encoding="utf-8")
    if not out.audit_report_found or out.opinion == "nenalezeno":
        return None
    page = pages[out.page - 1] + 1 if out.page and 1 <= out.page <= len(pages) else None
    return {"opinion": out.opinion, "going_concern": out.going_concern, "quote": out.quote,
            "page": page, "pdf": path.name}


def extract(ico: str, paths: list[Path], *, refresh: bool = False, allow_scan: bool = False) -> dict | None:
    """Pages that mention the auditor first. allow_scan: the filing is known to contain an auditor's
    report (its type says so); when the text pages do not hold it (often a scanned signed report, or the
    words matched in the notes), try the pages without a text layer."""
    candidates = [_best(paths, find_audit_pages)]
    if allow_scan:
        candidates += [_best(paths, find_scan_pages), _best(paths, find_other_scan_pages)]
    for cand in candidates:
        if cand is not None:
            found = _ask(ico, *cand, refresh)
            if found:
                return found
    return None
