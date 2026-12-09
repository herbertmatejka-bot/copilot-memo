"""Proposed covenants (plan 4.6)."""
from __future__ import annotations

from cmc import config


def _fmt(x: float) -> str:
    return f"{x:,.1f}".replace(",", " ").replace(".", ",")


def propose(net_debt_ebitda: float | None, rules: dict | None = None,
            repayment_unverified: bool = False) -> list[str]:
    cfg = (rules or config.rules())["covenants"]
    lev = cfg["max_net_debt_ebitda"]
    out = []
    if net_debt_ebitda is not None:
        limit = min(max(net_debt_ebitda, 0.0) + lev["headroom"], lev["cap"])
        out.append(f"Čistý dluh / EBITDA nejvýše {_fmt(limit)}x (aktuálně {_fmt(net_debt_ebitda)}x "
                   f"+ rezerva {_fmt(lev['headroom'])}x, strop {_fmt(lev['cap'])}x)")
    else:
        out.append(f"Čistý dluh / EBITDA nejvýše {_fmt(lev['cap'])}x (aktuální hodnotu nelze spočítat)")
    out.append(f"DSCR nejméně {_fmt(cfg['min_dscr'])}x, testováno ročně")
    out.append(f"Informační povinnost: {cfg['reporting']}")
    if repayment_unverified:
        out.append(f"Podmínka čerpání: {cfg['unverified_repayment']}")
    return out
