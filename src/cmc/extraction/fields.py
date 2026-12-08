"""Catalogue of Statement fields: statement kind, Czech line label (vyhláška 500/2002 Sb.)
and row number in the full-scope tax-portal XML (rozsah "P").

XML rows verified on 2026-12-08 against a full-scope statement where PDF and XML were filed
together (Strojírny Prostějov 2024). Element tags: VetaUA = aktiva (kc_netto / kc_netto_min),
VetaUD = pasiva, VetaUB = VZZ (kc_sled = current period, kc_min = previous period).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Field:
    name: str
    kind: Literal["rozvaha", "vzz"]
    line: str  # line code as printed in the statement, used in source tags
    label: str  # Czech label for the prompt
    xml: tuple[tuple[str, int], ...] = ()  # (tag, row); several rows are summed


FIELDS: tuple[Field, ...] = (
    # Rozvaha – aktiva
    Field("total_assets", "rozvaha", "AKTIVA CELKEM", "AKTIVA CELKEM", (("VetaUA", 1),)),
    Field("fixed_assets", "rozvaha", "B.", "B. Stálá aktiva", (("VetaUA", 3),)),
    Field("current_assets", "rozvaha", "C.", "C. Oběžná aktiva", (("VetaUA", 37),)),
    Field("inventories", "rozvaha", "C.I.", "C.I. Zásoby", (("VetaUA", 38),)),
    Field("receivables", "rozvaha", "C.II.", "C.II. Pohledávky (celkem)", (("VetaUA", 46),)),
    Field("short_term_receivables", "rozvaha", "C.II.2.", "C.II.2. Krátkodobé pohledávky", (("VetaUA", 57),)),
    Field("trade_receivables", "rozvaha", "C.II.2.1.", "C.II.2.1. Krátkodobé pohledávky z obchodních vztahů",
          (("VetaUA", 58),)),
    Field("short_term_fin_assets", "rozvaha", "C.III.", "C.III. Krátkodobý finanční majetek", (("VetaUA", 68),)),
    Field("cash", "rozvaha", "C.IV.", "C.IV. Peněžní prostředky", (("VetaUA", 71),)),
    # Rozvaha – pasiva
    Field("total_liabilities_equity", "rozvaha", "PASIVA CELKEM", "PASIVA CELKEM", (("VetaUD", 1),)),
    Field("equity", "rozvaha", "A.", "A. Vlastní kapitál", (("VetaUD", 2),)),
    Field("retained_earnings", "rozvaha", "A.IV.", "A.IV. Výsledek hospodaření minulých let (+/-)",
          (("VetaUD", 18),)),
    Field("profit_current", "rozvaha", "A.V.", "A.V. Výsledek hospodaření běžného účetního období (+/-)",
          (("VetaUD", 22),)),
    Field("provisions", "rozvaha", "B.", "B. Rezervy", (("VetaUD", 25),)),
    Field("liabilities", "rozvaha", "C.", "C. Závazky", (("VetaUD", 30),)),
    Field("long_term_liabilities", "rozvaha", "C.I.", "C.I. Dlouhodobé závazky", (("VetaUD", 31),)),
    Field("short_term_liabilities", "rozvaha", "C.II.", "C.II. Krátkodobé závazky", (("VetaUD", 46),)),
    Field("bank_loans_long", "rozvaha", "C.I.2.", "C.I.2. Závazky k úvěrovým institucím (dlouhodobé)",
          (("VetaUD", 35),)),
    Field("bank_loans_short", "rozvaha", "C.II.2.", "C.II.2. Závazky k úvěrovým institucím (krátkodobé)",
          (("VetaUD", 50),)),
    Field("bonds", "rozvaha", "C.I.1.+C.II.1.", "Vydané dluhopisy (C.I.1. + C.II.1., součet)",
          (("VetaUD", 32), ("VetaUD", 47))),
    Field("trade_payables", "rozvaha", "C.II.4.", "C.II.4. Krátkodobé závazky z obchodních vztahů",
          (("VetaUD", 52),)),
    # VZZ – druhové členění
    Field("revenue_products_services", "vzz", "I.", "I. Tržby z prodeje výrobků a služeb", (("VetaUB", 1),)),
    Field("revenue_goods", "vzz", "II.", "II. Tržby za prodej zboží", (("VetaUB", 2),)),
    Field("cogs_material", "vzz", "A.", "A. Výkonová spotřeba", (("VetaUB", 3),)),
    Field("personnel_costs", "vzz", "D.", "D. Osobní náklady", (("VetaUB", 9),)),
    Field("depreciation", "vzz", "E.", "E. Úpravy hodnot v provozní oblasti", (("VetaUB", 14),)),
    Field("operating_profit", "vzz", "*", "* Provozní výsledek hospodaření (+/-)", (("VetaUB", 30),)),
    Field("interest_expense", "vzz", "J.", "J. Nákladové úroky a podobné náklady", (("VetaUB", 43),)),
    Field("profit_before_tax", "vzz", "**", "** Výsledek hospodaření před zdaněním (+/-)", (("VetaUB", 49),)),
    Field("income_tax", "vzz", "L.", "L. Daň z příjmů", (("VetaUB", 50),)),
    Field("net_profit", "vzz", "***", "*** Výsledek hospodaření za účetní období (+/-)", (("VetaUB", 55),)),
    Field("total_revenues", "vzz", "Čistý obrat", "* Čistý obrat za účetní období", (("VetaUB", 56),)),
)

FIELD_NAMES = tuple(f.name for f in FIELDS)
BY_NAME = {f.name: f for f in FIELDS}
