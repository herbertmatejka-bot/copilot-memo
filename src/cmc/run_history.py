"""History of pipeline runs per company: tokens and API cost of every run.

Each run that called the LLM leaves runs/{ico}/{YYYYmmdd-HHMMSS}/run_meta.json (written by memo
generation, or by `record` when no memo was made). Cached extraction costs nothing in the run that
reads it, so the split into extraction and memo shows which runs actually paid for extraction.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from cmc import config, llm

_EXTRACTION_PREFIXES = ("extract", "audit")


def _label_run(run_id: str) -> str:
    try:
        return datetime.strptime(run_id, "%Y%m%d-%H%M%S").strftime("%d. %m. %Y %H:%M")
    except ValueError:
        return run_id


def summarize(meta: dict[str, Any], run_id: str) -> dict[str, Any]:
    calls = meta.get("calls") or []
    extraction = sum(c.get("cost_usd", 0) for c in calls if c.get("label", "").startswith(_EXTRACTION_PREFIXES))
    total = sum(c.get("cost_usd", 0) for c in calls)
    return {
        "Běh": _label_run(run_id),
        "Model": meta.get("model"),
        "Stupeň": meta.get("grade"),
        "Volání": len(calls),
        "Tokeny vstup": sum(c.get("input_tokens", 0) for c in calls),
        "Tokeny výstup": sum(c.get("output_tokens", 0) for c in calls),
        "Tokeny z cache": sum(c.get("cache_read_tokens", 0) for c in calls),
        "Extrakce ($)": round(extraction, 4),
        "Memo ($)": round(total - extraction, 4),
        "Cena ($)": round(total, 4),
    }


def history(ico: str, root: Path | None = None) -> list[dict[str, Any]]:
    """Runs of one company, newest first: {"id", "summary", "calls"}."""
    base = (root or config.RUNS_DIR) / ico
    out = []
    for path in sorted(base.glob("*/run_meta.json"), reverse=True) if base.exists() else []:
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        run_id = path.parent.name
        out.append({"id": run_id, "summary": summarize(meta, run_id), "calls": meta.get("calls") or []})
    return out


def record(ico: str, calls: list[dict], extra: dict[str, Any] | None = None,
           root: Path | None = None) -> Path | None:
    """Store a run that called the LLM but produced no memo (memo generation writes its own)."""
    if not calls:
        return None
    path = (root or config.RUNS_DIR) / ico / datetime.now().strftime("%Y%m%d-%H%M%S") / "run_meta.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = llm.usage.summary() | {"calls": calls} | (extra or {})
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return path
