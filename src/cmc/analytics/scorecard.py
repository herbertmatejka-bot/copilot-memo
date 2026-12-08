"""Scorecard -> grade A–E and recommendation (plan 4.6)."""
from __future__ import annotations

from cmc import config
from cmc.analytics.in05 import zone
from cmc.models import Signal

RECOMMENDATION = {"A": "schválit", "B": "schválit", "C": "schválit s podmínkami",
                  "D": "nedoporučit", "E": "nedoporučit"}


def score(in05_value: float | None, signals: list[Signal], rules: dict | None = None) -> tuple[int, str, dict]:
    """Return (points, grade, breakdown)."""
    cfg = (rules or config.rules())["scorecard"]
    z = zone(in05_value)
    key = {"value": "above_1_6", "grey": "grey", "distress": "below_0_9", None: "unknown"}[z]
    points = cfg["in05_points"][key]
    breakdown = {"in05": points}
    for s in signals:
        if s.status == "triggered":
            p = cfg["severity_points"][s.severity]
            breakdown[s.code] = p
            points += p
    grade = next(g for g, (lo, hi) in cfg["grades"].items() if lo <= points <= hi)
    if any(s.code in cfg["force_E_if"] and s.status == "triggered" for s in signals):
        grade = "E"
    return points, grade, breakdown
