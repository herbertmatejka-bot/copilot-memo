"""Sbírka listin (or.justice.cz) – list filed documents and download financial statements.

There is no API; we parse HTML. Structure verified on 2026-12-08 (fixtures in tests/fixtures/html):
  search:  /ias/ui/rejstrik-$firma?ico={ico}       -> link "./vypis-sl-firma?subjektId={id}"
  list:    /ias/ui/vypis-sl-firma?subjektId={id}   -> <table class="list">, one row per document,
           columns: Číslo listiny | Typ listiny | Vznik | Došlo na soud | Založeno do SL | Stránek
           (no pagination – all documents on one page)
  detail:  /ias/ui/vypis-sl-detail?dokument=...    -> rows "Digitální podoba:" with links
           /ias/content/download?id=...  These ids are session-bound and expire, so a file must
           be downloaded right after its detail page was loaded in the same HTTP session.
Statements filed via the tax authority ("předána prostřednictvím správce daně") also carry an
XML file with structured statement rows next to the PDF.

Politeness: max 1 request/s to or.justice.cz (config/rules.yaml -> http.min_interval_s).
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from cmc import config, http
from cmc.models import FilingDocument, FilingFile

BASE = "https://or.justice.cz/ias/ui/"
ORIGIN = "https://or.justice.cz"

_FIN_KEYWORDS = ("účetní závěrka", "výroční zpráva")


class SubjectNotFound(LookupError):
    pass


# --- Parsing (pure functions, tested on fixtures) --------------------------------------------


def _parse_date(text: str) -> date | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%d.%m.%Y").date()
    except ValueError:
        return None


def parse_years(doc_type: str) -> list[int]:
    """Fiscal years a document covers, e.g. "účetní závěrka [2024] , zpráva auditora [2024]".

    Bracketed years are authoritative; older entries use "r. 2009" or a bare "2010".
    Numbers after a register section letter ("B 2033") are file numbers, not years.
    """
    years = re.findall(r"\[(\d{4})\]", doc_type)
    if not years:
        years = re.findall(r"\br\.\s?((?:19|20)\d{2})(?!\d)", doc_type)
    if not years:
        years = re.findall(r"(?<![\d/])(?<![A-Z] )((?:19|20)\d{2})(?![\d/])", doc_type)
    return sorted({int(y) for y in years}, reverse=True)


def is_financial_type(doc_type: str) -> bool:
    t = doc_type.lower()
    return any(k in t for k in _FIN_KEYWORDS)


def parse_subject_id(search_html: str) -> str | None:
    m = re.search(r"vypis-sl-firma\?subjektId=(\d+)", search_html)
    return m.group(1) if m else None


def parse_document_list(list_html: str) -> list[FilingDocument]:
    soup = BeautifulSoup(list_html, "lxml")
    table = soup.find("table", class_="list")
    if table is None:
        return []
    docs: list[FilingDocument] = []
    for tr in table.find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) < 5:
            continue  # header row
        link = tr.find("a", href=re.compile(r"vypis-sl-detail"))
        if link is None:
            continue
        text = [c.get_text(" ", strip=True).replace("\xa0", " ") for c in cells]
        doc_type = re.sub(r"\s+", " ", text[1])
        docs.append(
            FilingDocument(
                number=text[0],
                doc_type=doc_type,
                years=parse_years(doc_type),
                created_on=_parse_date(text[2]),
                received_on=_parse_date(text[3]),
                filed_on=_parse_date(text[4]),
                detail_url=urljoin(BASE, link["href"]),
                is_financial=is_financial_type(doc_type),
            )
        )
    return docs


_FILE_RE = re.compile(r"^(?P<name>.*?)\s*\((?P<size>\d+)\s*kB(?:,\s*počet stran:\s*(?P<pages>\d+))?\)?\s*$")


def parse_detail_files(detail_html: str) -> list[FilingFile]:
    soup = BeautifulSoup(detail_html, "lxml")
    files: list[FilingFile] = []
    for a in soup.find_all("a", href=re.compile(r"/ias/content/download\?id=")):
        label = a.get_text(" ", strip=True)
        m = _FILE_RE.match(label)
        name = (m.group("name") if m else label).strip()
        if not name or name.startswith("("):
            name = ""  # old scanned filings have no file name, only "(603 kB, počet stran: 25)"
        files.append(
            FilingFile(
                name=name,
                size_kb=int(m.group("size")) if m else None,
                pages=int(m.group("pages")) if m and m.group("pages") else None,
                url=urljoin(ORIGIN, a["href"]),
            )
        )
    return files


def _type_priority(doc_type: str) -> int:
    """Higher is better for extracting statements; 0 = not usable for analysis."""
    t = doc_type.lower()
    if "zahajovací rozvaha" in t:
        return 0  # opening balance sheet (e.g. after a merger) – no income statement, not a year
    if "účetní závěrka" in t:
        # an attachment-only filing ("účetní závěrka [2014] příloha") has no balance sheet
        only_notes = "příloha" in t and "rozvaha" not in t and "," not in t
        return 1 if only_notes else 3
    if "výroční zpráva" in t:
        return 2  # annual reports usually contain the full statements
    return 0


def _pick_key(doc: FilingDocument) -> tuple:
    # Individual statements are in scope, consolidated are not (plan ch. 8): prefer individual.
    individual = "konsolid" not in doc.doc_type.lower()
    return (individual, _type_priority(doc.doc_type), doc.filed_on or date.min)


def pick_financial_statements(docs: list[FilingDocument], years: int = 3) -> list[FilingDocument]:
    """Best document for each of the latest `years` fiscal years, newest first."""
    best: dict[int, FilingDocument] = {}
    for doc in docs:
        if not doc.is_financial or not doc.years or _type_priority(doc.doc_type) == 0:
            continue
        year = max(doc.years)
        current = best.get(year)
        if current is None or _pick_key(doc) > _pick_key(current):
            best[year] = doc
    return [best[y] for y in sorted(best, reverse=True)[:years]]


# --- Fetching --------------------------------------------------------------------------------


def _get_html(url: str) -> str:
    resp = http.request("GET", url)
    resp.raise_for_status()
    return resp.text


def find_subject_id(ico: str, *, refresh: bool = False) -> str:
    cache = config.company_cache_dir(ico) / "sl_subject.json"
    if cache.exists() and not refresh:
        return json.loads(cache.read_text(encoding="utf-8"))["subjektId"]
    html = _get_html(f"{BASE}rejstrik-$firma?ico={ico}")
    sid = parse_subject_id(html)
    if sid is None:
        raise SubjectNotFound(f"IČO {ico} nebylo ve veřejném rejstříku nalezeno")
    cache.write_text(json.dumps({"subjektId": sid}), encoding="utf-8")
    return sid


def list_documents(ico: str, *, refresh: bool = False) -> list[FilingDocument]:
    """All documents in Sbírka listin for the company (cached as JSON)."""
    cache = config.company_cache_dir(ico) / "sl_documents.json"
    if cache.exists() and not refresh:
        docs = [FilingDocument.model_validate(d) for d in json.loads(cache.read_text(encoding="utf-8"))]
        # re-derive parsed fields so parser fixes apply to cached lists too
        return [d.model_copy(update={"years": parse_years(d.doc_type),
                                     "is_financial": is_financial_type(d.doc_type)}) for d in docs]
    sid = find_subject_id(ico, refresh=refresh)
    docs = parse_document_list(_get_html(f"{BASE}vypis-sl-firma?subjektId={sid}"))
    cache.write_text(json.dumps([d.model_dump(mode="json") for d in docs], ensure_ascii=False, indent=1),
                     encoding="utf-8")
    return docs


def _safe_name(name: str) -> str:
    name = name.replace("+", " ")
    name = re.sub(r"[^\w.\- ]", "_", name, flags=re.UNICODE)
    return re.sub(r"\s+", "_", name).strip("_")[:120] or "file"


def doc_cache_dir(ico: str, doc: FilingDocument) -> Path:
    return config.company_cache_dir(ico) / "sl" / _safe_name(doc.number.replace("/", "-"))


_CONTENT_EXT = {"application/pdf": ".pdf", "application/xml": ".xml", "text/xml": ".xml",
                "application/xhtml+xml": ".xhtml"}


def download(ico: str, doc: FilingDocument, *, kinds: tuple[str, ...] = (".pdf", ".xml", ".xhtml"),
             refresh: bool = False) -> list[Path]:
    """Download the document's files (PDF and tax-portal XML) into the cache; return local paths.

    Reloads the detail page first because download links are session-bound.
    """
    target = doc_cache_dir(ico, doc)
    manifest = target / "files.json"
    if manifest.exists() and not refresh:
        names = json.loads(manifest.read_text(encoding="utf-8"))["files"]
        paths = [target / n for n in names]
        if paths and all(p.exists() for p in paths):  # empty = nothing usable yet, retry
            return paths
    files = parse_detail_files(_get_html(doc.detail_url))
    target.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for i, f in enumerate(files, 1):
        if f.name and not f.name.lower().endswith(kinds):
            continue
        resp = http.request("GET", f.url)
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "").split(";")[0].strip()
        if ctype == "text/html":
            raise http.FetchError(f"Odkaz na soubor {f.name or i} vypršel (vrácena HTML stránka)")
        name = f.name
        if not name:  # unnamed scan: keep it only if it is a supported type
            ext = _CONTENT_EXT.get(ctype)
            if ext is None or ext not in kinds:
                continue
            name = f"soubor_{i}{ext}"
        path = target / _safe_name(name)
        path.write_bytes(resp.content)
        saved.append(path)
    doc_with_files = doc.model_copy(update={"files": files})
    manifest.write_text(json.dumps({"files": [p.name for p in saved],
                                    "document": doc_with_files.model_dump(mode="json")},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    return saved
