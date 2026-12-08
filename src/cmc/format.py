"""Czech number formatting and source tags – shared by the memo, validator and UI.

Every number shown to the LLM is preformatted here, so the validator can match the text exactly.
"""
from __future__ import annotations

from cmc.extraction.fields import BY_NAME
from cmc.models import Metric, Statement

NBSP = " "


def num(x: float | None, decimals: int = 0) -> str | None:
    if x is None:
        return None
    s = f"{x:,.{decimals}f}".replace(",", " ").replace(".", ",")
    return s.replace("-", "−") if s.startswith("-") else s


def money(x: float | None) -> str | None:
    s = num(x, 0)
    return None if s is None else f"{s} tis. Kč"


def metric_display(value: float | None, unit: str) -> str | None:
    if value is None:
        return None
    if unit == "%":
        return f"{num(value, 1)} %"
    if unit == "x":
        return f"{num(value, 2)}x"
    if unit == "dny":
        return f"{num(value, 0)} dní"
    if unit == "index":
        return num(value, 2)
    return money(value)


def statement_tag(s: Statement, field: str) -> str:
    f = BY_NAME[field]
    ref = s.sources.get(field)
    if ref is not None and ref.kind == "input":
        return "[Vstup analytika]"
    line = ref.line if ref and ref.line else f.line
    kind = "Rozvaha" if f.kind == "rozvaha" else "VZZ"
    return f"[{kind} {s.year}, ř. {line}]"


def metric_tag(label: str) -> str:
    return f"[Výpočet: {label}]"


def benchmark_tag(nace2: str | None) -> str:
    return f"[MPO, NACE {nace2}]" if nace2 else "[MPO]"


def metric_item(m: Metric | None, label: str, missing_reason: str | None = None) -> dict:
    if m is None:
        return {"label": label, "display": None, "ref": None, "missing_reason": missing_reason or "nelze spočítat"}
    disp = metric_display(m.value, m.unit)
    return {"label": label, "year": m.year, "display": disp, "ref": metric_tag(label) if disp else None,
            "missing_reason": None if disp else (missing_reason or "nelze spočítat")}
