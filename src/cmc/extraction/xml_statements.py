"""Deterministic parser of tax-portal XML statements (UcetniZaverka) -> Statement.

Used as ground truth to measure LLM extraction accuracy. Only full-scope statements
(uv_rozsah="P") are mapped; other scopes use different row numbers and return None.
One XML yields two years: current (kc_netto / kc_sled) and previous (kc_netto_min / kc_min).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path

from cmc.extraction.fields import FIELDS
from cmc.models import SourceRef, Statement

_CUR = {"VetaUA": "kc_netto", "VetaUD": "kc_sled", "VetaUB": "kc_sled"}
_PREV = {"VetaUA": "kc_netto_min", "VetaUD": "kc_min", "VetaUB": "kc_min"}


def _d(text: str) -> date:
    return datetime.strptime(text.strip(), "%d.%m.%Y").date()


def parse_xml(content: bytes | str, doc_url: str | None = None) -> list[Statement] | None:
    root = ET.fromstring(content)
    hdr = root.find("VetaD")
    if hdr is None or hdr.get("uv_rozsah") != "P":
        return None
    rows: dict[tuple[str, int], dict[str, str]] = {}
    for el in root:
        if "c_radku" in el.attrib:
            rows[(el.tag, int(el.get("c_radku")))] = el.attrib
    if not rows:  # header-only XML (seen in Sbírka listin): no data, not a statement of zeros
        return None
    has_pl = any(tag == "VetaUB" for tag, _ in rows)
    period_end = _d(hdr.get("d_uv"))
    out = []
    for cols, year, pend in ((_CUR, period_end.year, period_end),
                             (_PREV, period_end.year - 1, period_end.replace(year=period_end.year - 1))):
        values: dict[str, float | None] = {}
        sources: dict[str, SourceRef] = {}
        for f in FIELDS:
            if f.kind == "vzz" and not has_pl:
                values[f.name] = None
                continue
            total, seen = 0.0, False
            for tag, row in f.xml:
                raw = rows.get((tag, row), {}).get(cols[tag])
                if raw not in (None, ""):
                    total += float(raw)
                    seen = True
            # A full-scope form lists every row; a missing row means zero, not unknown.
            values[f.name] = total if seen else 0.0
            sources[f.name] = SourceRef(kind=f.kind, year=year, line=f.line, doc_url=doc_url)
        out.append(Statement(year=year, period_end=pend, unit_original="tis. Kč (XML)",
                             abbreviated=not has_pl, sources=sources, **values))
    return out


def parse_file(path: Path) -> list[Statement] | None:
    return parse_xml(path.read_bytes(), doc_url=str(path))
