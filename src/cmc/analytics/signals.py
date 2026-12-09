"""Risk signals driven by config/rules.yaml (plan 4.5). Pure function evaluate()."""
from __future__ import annotations

from datetime import date

from cmc import config
from cmc.analytics.metrics import get, ref
from cmc.extraction.checks import CheckReport
from cmc.models import CompanyProfile, FilingDocument, IsirResult, Metric, Signal, SourceRef, Statement

LABELS = {
    "negative_equity": "Záporný vlastní kapitál",
    "losses_two_years": "Ztráta dva roky po sobě",
    "revenue_drop": "Výrazný pokles tržeb",
    "high_leverage": "Vysoké zadlužení (čistý dluh / EBITDA)",
    "low_interest_cover": "Nízké úrokové krytí",
    "low_dscr": "Nízké krytí dluhové služby (DSCR)",
    "low_dscr_conservative": "Nízké DSCR v konzervativní variantě (vč. krátkodobých úvěrů)",
    "low_current_ratio": "Nízká běžná likvidita",
    "negative_ebitda": "Záporná EBITDA",
    "insolvency": "Insolvenční řízení",
    "late_or_missing_filing": "Pozdní nebo chybějící účetní závěrka",
    "young_company": "Krátká historie firmy",
    "audit_qualification": "Výhrada auditora / going concern",
    "identity_check_failed": "Nesoulad účetních identit (kvalita dat)",
}


def _fmt(x: float, d: int = 2) -> str:
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


def _months(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month) - (1 if b.day < a.day else 0)


def evaluate(*, statements: list[Statement], metrics: list[Metric], in05: Metric | None,
             dscr: float | None, profile: CompanyProfile | None, isir: IsirResult | None,
             documents: list[FilingDocument], checks: list[CheckReport],
             audit: dict | None = None, today: date | None = None, rules: dict | None = None,
             dscr_conservative: float | None = None) -> list[Signal]:
    today = today or date.today()
    cfg = (rules or config.rules())["signals"]
    stmts = sorted(statements, key=lambda s: s.year, reverse=True)
    last = stmts[0] if stmts else None
    out: list[Signal] = []

    def add(code: str, status: str, evidence: str, sources: list[SourceRef] | None = None) -> None:
        out.append(Signal(code=code, severity=cfg[code]["severity"], status=status, evidence=evidence,
                          sources=sources or []))

    def metric_rule(code: str, name: str, cmp, fmt_val, why_missing: str) -> None:
        m = get(metrics, name, last.year) if last else None
        if m is None or m.value is None:
            add(code, "unknown", why_missing, m.inputs if m else [])
            return
        thr = cfg[code]["threshold"]
        add(code, "triggered" if cmp(m.value, thr) else "ok", fmt_val(m.value, thr), m.inputs)

    # equity
    if last and last.equity is not None:
        add("negative_equity", "triggered" if last.equity < 0 else "ok",
            f"vlastní kapitál {last.year}: {_fmt(last.equity, 0)} tis. Kč", [ref(last, "equity")])
    else:
        add("negative_equity", "unknown", "vlastní kapitál není k dispozici")

    # losses in the last two years
    two = [s for s in stmts[:2] if s.net_profit is not None]
    if len(stmts) >= 2 and len(two) == 2 and two[0].year - two[1].year == 1:
        trig = all(s.net_profit < 0 for s in two)
        add("losses_two_years", "triggered" if trig else "ok",
            "; ".join(f"VH {s.year}: {_fmt(s.net_profit, 0)} tis. Kč" for s in two),
            [ref(s, "net_profit") for s in two])
    else:
        add("losses_two_years", "unknown", "výsledek hospodaření není k dispozici za dva po sobě jdoucí roky")

    metric_rule("revenue_drop", "revenue_growth", lambda v, t: v < t * 100,
                lambda v, t: f"meziroční změna tržeb {_fmt(v, 1)} % (práh {_fmt(t * 100, 0)} %)",
                "růst tržeb nelze spočítat (chybí tržby za dva roky)")

    # leverage: needs positive EBITDA
    e = get(metrics, "ebitda", last.year) if last else None
    if e is not None and e.value is not None and e.value <= 0:
        add("high_leverage", "unknown", "EBITDA není kladná, poměr čistý dluh / EBITDA nemá smysl", e.inputs)
    else:
        metric_rule("high_leverage", "net_debt_ebitda", lambda v, t: v > t,
                    lambda v, t: f"čistý dluh / EBITDA {_fmt(v)}x (práh {_fmt(t, 1)}x)",
                    "čistý dluh nebo EBITDA nelze spočítat")

    # interest cover: zero interest means no debt burden -> ok
    ic = get(metrics, "interest_cover", last.year) if last else None
    if last and (last.interest_expense or 0) == 0 and last.interest_expense is not None:
        add("low_interest_cover", "ok", "firma nevykazuje nákladové úroky", [ref(last, "interest_expense")])
    else:
        metric_rule("low_interest_cover", "interest_cover", lambda v, t: v < t,
                    lambda v, t: f"úrokové krytí {_fmt(v)}x (práh {_fmt(t, 1)}x)",
                    "úrokové krytí nelze spočítat (chybí VZZ)")
    del ic

    thr = cfg["low_dscr"]["threshold"]
    if dscr is None:
        add("low_dscr", "unknown", "DSCR nelze spočítat (chybí EBITDA, daň nebo parametry úvěru)")
    else:
        add("low_dscr", "triggered" if dscr < thr else "ok",
            f"pro forma DSCR {_fmt(dscr)}x (práh {_fmt(thr, 1)}x)", [SourceRef(kind="calc")])

    thr = cfg["low_dscr_conservative"]["threshold"]
    if dscr_conservative is None:
        add("low_dscr_conservative", "unknown",
            "konzervativní DSCR nelze spočítat (chybí EBITDA, daň nebo krátkodobé bankovní úvěry)")
    else:
        add("low_dscr_conservative", "triggered" if dscr_conservative < thr else "ok",
            f"DSCR včetně krátkodobých bankovních úvěrů {_fmt(dscr_conservative)}x (práh {_fmt(thr, 1)}x)",
            [SourceRef(kind="calc")])

    metric_rule("low_current_ratio", "current_ratio", lambda v, t: v < t,
                lambda v, t: f"běžná likvidita {_fmt(v)}x (práh {_fmt(t, 1)}x)",
                "běžnou likviditu nelze spočítat")

    if e is None or e.value is None:
        add("negative_ebitda", "unknown", "EBITDA nelze spočítat (chybí VZZ)", e.inputs if e else [])
    else:
        add("negative_ebitda", "triggered" if e.value < 0 else "ok",
            f"EBITDA {e.year}: {_fmt(e.value, 0)} tis. Kč", e.inputs)

    # insolvency within 5 years
    if isir is None or isir.status == "unknown":
        add("insolvency", "unknown", "insolvenční rejstřík se nepodařilo ověřit", [SourceRef(kind="isir")])
    else:
        cutoff = date(today.year - 5, today.month, min(today.day, 28))
        recent = [p for p in isir.proceedings if p.ended is None or p.ended >= cutoff
                  or (p.started and p.started >= cutoff)]
        if recent:
            add("insolvency", "triggered",
                "; ".join(f"{p.file_number}, {p.status or 'stav neuveden'}" for p in recent),
                [SourceRef(kind="isir", doc_url=p.url) for p in recent])
        else:
            add("insolvency", "ok", "v ISIR není řízení za posledních 5 let", [SourceRef(kind="isir")])

    # filing discipline
    months_cfg = cfg["late_or_missing_filing"]["months_after_year_end"]
    fin = [d for d in documents if d.is_financial and d.years]
    if not fin:
        add("late_or_missing_filing", "unknown" if not stmts else "triggered",
            "ve Sbírce listin nebyla nalezena žádná účetní závěrka")
    else:
        latest_year = max(max(d.years) for d in fin)
        overdue = _months(date(latest_year, 12, 31), today) > months_cfg + 12
        late = []
        for d in fin:
            y = max(d.years)
            arrived = d.received_on or d.filed_on
            if y >= today.year - 4 and arrived and _months(date(y, 12, 31), arrived) > months_cfg:
                late.append(f"{y} došla {arrived.day}. {arrived.month}. {arrived.year}")
        if overdue:
            fy = ""
            if last and last.period_end and (last.period_end.month, last.period_end.day) != (12, 31):
                pe = last.period_end
                fy = f" (hospodářský rok končící {pe.day}. {pe.month}. {pe.year}, ve výkazech rok {last.year})"
            add("late_or_missing_filing", "triggered",
                f"poslední závěrka ve Sbírce listin je za rok {latest_year}{fy}; novější chybí")
        elif late:
            add("late_or_missing_filing", "triggered", "závěrka podána po lhůtě: " + "; ".join(sorted(set(late))))
        else:
            add("late_or_missing_filing", "ok", f"poslední závěrka za rok {latest_year}, podávány včas")

    years_cfg = cfg["young_company"]["years"]
    if profile is None or profile.founded is None:
        add("young_company", "unknown", "datum vzniku není známo", [SourceRef(kind="ares")])
    else:
        age = _months(profile.founded, today) / 12
        add("young_company", "triggered" if age < years_cfg else "ok",
            f"firma vznikla {profile.founded.day}. {profile.founded.month}. {profile.founded.year} "
            f"({_fmt(age, 1)} roku)", [SourceRef(kind="ares")])

    if audit and audit.get("not_in_registry"):
        last_rep = audit.get("last_report_filed")
        add("audit_qualification", "unknown",
            "ve Sbírce listin není zpráva auditora k posledním závěrkám"
            + (f" (poslední byla založena v roce {last_rep})" if last_rep else "")
            + "; menší účetní jednotky nemusí mít povinný audit, výrok nelze ověřit")
    elif not audit:
        add("audit_qualification", "unknown", "zpráva auditora existuje, ale výrok se nepodařilo vytěžit")
    else:
        bad = audit.get("opinion") in ("s výhradou", "záporný", "odmítnutí") or audit.get("going_concern")
        add("audit_qualification", "triggered" if bad else "ok",
            f"výrok: {audit.get('opinion')}; going concern: {'ano' if audit.get('going_concern') else 'ne'}",
            [SourceRef(kind="text", page=audit.get("page"))])

    recent_checks = [c for c in checks if last and c.year >= last.year - 2]
    if not recent_checks:
        add("identity_check_failed", "unknown", "výkazy nejsou k dispozici")
    else:
        failed = [c for c in recent_checks if not c.passed]
        add("identity_check_failed", "triggered" if failed else "ok",
            "nesoulad v letech " + ", ".join(str(c.year) for c in failed) if failed
            else "účetní identity souhlasí")
    return out
