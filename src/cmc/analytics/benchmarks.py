"""Industry benchmarks by NACE division (plan 4.4).

data/benchmarks/mpo_nace2.csv: nace2,year,metric,value – values in the same units as Metric
(percentages in percentage points, ratios as x, days as dny). Source: MPO, "Finanční analýza
podnikové sféry". The latest available year <= metric year is used. ±10 % relative = "within".
"""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

from cmc import config
from cmc.models import Metric

PATH = config.ROOT / "data" / "benchmarks" / "mpo_nace2.csv"


@lru_cache(maxsize=4)
def load(path: Path = PATH) -> dict[tuple[str, str], dict[int, float]]:
    table: dict[tuple[str, str], dict[int, float]] = {}
    if not path.exists():
        return table
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                key = (row["nace2"].strip().zfill(2), row["metric"].strip())
                table.setdefault(key, {})[int(row["year"])] = float(row["value"])
            except (KeyError, ValueError):
                continue
    return table


def lookup(nace2: str | None, metric: str, year: int,
           table: dict[tuple[str, str], dict[int, float]] | None = None) -> float | None:
    if not nace2:
        return None
    series = (table if table is not None else load()).get((nace2.zfill(2), metric))
    if not series:
        return None
    years = [y for y in series if y <= year] or list(series)
    return series[max(years)]


def compare(value: float | None, bench: float | None) -> str | None:
    if value is None or bench is None:
        return None
    if bench == 0:
        return "within" if value == 0 else ("above" if value > 0 else "below")
    if abs(value - bench) <= 0.1 * abs(bench):
        return "within"
    return "above" if value > bench else "below"


def apply(metrics: list[Metric], nace2: str | None, table=None) -> list[Metric]:
    out = []
    for m in metrics:
        b = lookup(nace2, m.name, m.year, table)
        out.append(m.model_copy(update={"benchmark": b, "vs_benchmark": compare(m.value, b)}))
    return out
