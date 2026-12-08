"""Fetch all raw inputs for one company into data/cache/{ico}/ (ARES, ISIR, Sbírka listin PDFs)."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from cmc.models import CompanyProfile, FilingDocument, IsirResult
from cmc.sources import ares, isir, sbirka_listin

log = logging.getLogger(__name__)


@dataclass
class FetchResult:
    ico: str
    profile: CompanyProfile | None = None
    isir: IsirResult | None = None
    statements: list[FilingDocument] = field(default_factory=list)
    files: dict[str, list[Path]] = field(default_factory=dict)  # doc number -> local files
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Usable for analysis: profile + at least one downloaded statement PDF."""
        return self.profile is not None and any(
            p.suffix.lower() == ".pdf" for paths in self.files.values() for p in paths
        )


def fetch_company(ico: str, *, years: int = 3, refresh: bool = False) -> FetchResult:
    ico = ares.normalize_ico(ico)
    res = FetchResult(ico=ico)
    try:
        res.profile = ares.get_profile(ico, refresh=refresh)
    except Exception as exc:
        res.errors.append(f"ARES: {exc}")
        return res  # invalid / unknown IČO – nothing else makes sense
    res.isir = isir.check(ico, refresh=refresh)
    if res.isir.status == "unknown":
        res.errors.append(f"ISIR: {res.isir.note}")
    try:
        docs = sbirka_listin.list_documents(ico, refresh=refresh)
        res.statements = sbirka_listin.pick_financial_statements(docs, years=years)
        if not res.statements:
            res.errors.append("Sbírka listin: žádná účetní závěrka nenalezena")
        for doc in res.statements:
            try:
                res.files[doc.number] = sbirka_listin.download(ico, doc, refresh=refresh)
            except Exception as exc:
                res.errors.append(f"Stažení {doc.number}: {exc}")
    except Exception as exc:
        res.errors.append(f"Sbírka listin: {exc} (použijte ruční nahrání PDF)")
    return res
