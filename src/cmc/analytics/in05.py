"""IN05 bankruptcy/creditworthiness index (Neumaierová, Neumaier 2005).

IN05 = 0.13·A/CZ + 0.04·EBIT/NÚ + 3.97·EBIT/A + 0.21·V/A + 0.09·OA/(KZ+KBÚ)
  A = aktiva celkem, CZ = cizí zdroje (rezervy + závazky), NÚ = nákladové úroky,
  V = výnosy (we use Čistý obrat; fallback tržby, flagged in the formula),
  OA = oběžná aktiva, KZ + KBÚ = krátkodobé závazky (since 2016 C.II. already includes
  short-term bank loans, so they are not added twice).
EBIT/NÚ is capped at 9; with zero interest the term is 9 (common practice).
Zones: > 1.6 creates value, 0.9–1.6 grey zone, < 0.9 distress.
Source: Neumaierová, I., Neumaier, I. (2005). Index IN05. In: Evropské finanční systémy,
Masarykova univerzita, Brno, s. 143–148.
"""
from __future__ import annotations

from typing import Literal

from cmc.analytics.metrics import ref, revenue
from cmc.models import Metric, Statement

INTEREST_CAP = 9.0
Zone = Literal["value", "grey", "distress"]


def zone(value: float | None) -> Zone | None:
    if value is None:
        return None
    if value > 1.6:
        return "value"
    if value >= 0.9:
        return "grey"
    return "distress"


ZONE_LABELS = {"value": "tvorba hodnoty (> 1,6)", "grey": "šedá zóna (0,9–1,6)", "distress": "ohrožení (< 0,9)"}


def compute(s: Statement) -> Metric:
    a, ebit, oa, kz = s.total_assets, s.operating_profit, s.current_assets, s.short_term_liabilities
    cz = None if s.provisions is None and s.liabilities is None else (s.provisions or 0.0) + (s.liabilities or 0.0)
    v, v_note = s.total_revenues, "V = čistý obrat"
    if v is None:
        v, v_note = revenue(s), "V = tržby (čistý obrat nevykázán)"
    inputs = [ref(s, f) for f in ("total_assets", "provisions", "liabilities", "operating_profit",
                                  "interest_expense", "total_revenues", "current_assets", "short_term_liabilities")]
    formula = f"0,13·A/CZ + 0,04·EBIT/NÚ + 3,97·EBIT/A + 0,21·V/A + 0,09·OA/KZ; {v_note}; EBIT/NÚ max 9"
    value = None
    if None not in (a, ebit, oa, kz, cz, v) and a and cz and kz:
        if s.interest_expense is None:
            value = None  # income statement incomplete
        else:
            cover = INTEREST_CAP if s.interest_expense <= 0 else min(ebit / s.interest_expense, INTEREST_CAP)
            value = 0.13 * a / cz + 0.04 * cover + 3.97 * ebit / a + 0.21 * v / a + 0.09 * oa / kz
    return Metric(name="in05", value=value, unit="index", year=s.year, formula=formula, inputs=inputs)
