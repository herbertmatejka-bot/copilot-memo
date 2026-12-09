"""Credit memo generation (plan 5.1): code builds the facts and tables, the LLM writes commentary,
the validator checks every number (5.2). Chapter 8 (sources) is a code template.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from cmc import config, format as fmt, llm
from cmc.analytics import in05 as in05_mod, metrics as M, scorecard, signals as S
from cmc.memo import validate as V
from cmc.models import AnalysisResult, LoanRequest
from cmc.pipeline import DataResult

log = logging.getLogger(__name__)

CHAPTERS = [  # (number, key, title, prompt)
    (1, "summary", "Shrnutí a doporučení", "memo_summary"),
    (2, "profile", "Profil klienta", "memo_profile"),
    (3, "loan", "Požadovaný úvěr", "memo_loan"),
    (4, "financials", "Finanční analýza", "memo_financials"),
    (5, "debt_service", "Dluhová služba", "memo_debt_service"),
    (6, "risks", "Rizika a signály", "memo_risks"),
    (7, "covenants", "Návrh podmínek a kovenantů", "memo_covenants"),
    (8, "sources", "Zdroje a kvalita dat", None),
]
TABLE_METRICS = ["revenue", "revenue_growth", "ebitda", "ebitda_margin", "ebit_margin", "roe", "equity_ratio",
                 "debt_ratio", "net_debt", "net_debt_ebitda", "interest_cover", "current_ratio", "quick_ratio",
                 "working_capital", "dso", "dio", "dpo"]
KEY_METRICS = ["revenue", "ebitda_margin", "equity_ratio", "net_debt_ebitda", "interest_cover", "current_ratio"]
SENS_LABELS = {"dscr_base": "Základní scénář", "dscr_conservative": "Konzervativní (+ krátkodobé úvěry)",
               "dscr_ebitda_minus_10": "EBITDA −10 %", "dscr_ebitda_minus_20": "EBITDA −20 %",
               "dscr_rate_plus_2": "Sazba +2 p. b."}
STATUS_CZ = {"triggered": "spuštěn", "ok": "v pořádku", "unknown": "neověřeno"}
SEVERITY_CZ = {"high": "vysoká", "medium": "střední", "low": "nízká"}


# --- facts -----------------------------------------------------------------------------------


def _missing_reason(a: AnalysisResult, name: str, year: int) -> str:
    """The concrete reason a metric is missing: look at its inputs first, generic text last."""
    s = next((x for x in a.statements if x.year == year), None)
    if s is None:
        return "výkazy za tento rok nejsou k dispozici"
    no_pl = M.revenue(s) is None and s.operating_profit is None
    if no_pl and name in ("revenue", "revenue_growth", "ebitda", "ebitda_margin", "ebit_margin", "roe",
                          "net_debt_ebitda", "interest_cover", "dso", "dio", "dpo"):
        return "závěrka neobsahuje výkaz zisku a ztráty"
    specific = {
        "revenue_growth": "chybí tržby předchozího roku",
        "ebitda": "chybí provozní výsledek nebo odpisy",
        "ebitda_margin": "chybí provozní výsledek nebo odpisy",
        "net_debt": "zkrácená rozvaha neuvádí bankovní úvěry" if M.financial_debt(s) is None else "chybí peněžní prostředky",
        "net_debt_ebitda": ("zkrácená rozvaha neuvádí bankovní úvěry" if M.financial_debt(s) is None
                            else "EBITDA není kladná nebo chybí"),
        "interest_cover": ("firma nevykazuje nákladové úroky" if s.interest_expense == 0
                           else "nákladové úroky nejsou ve výkazech uvedeny"),
        "roe": "vlastní kapitál není kladný" if (s.equity or 0) <= 0 else "chybí výsledek hospodaření",
        "quick_ratio": "chybí zásoby nebo krátkodobé závazky",
        "dso": "výkazy neuvádějí pohledávky z obchodních vztahů",
        "dpo": "výkazy neuvádějí závazky z obchodních vztahů",
        "dio": "výkazy neuvádějí zásoby",
    }
    if name in specific:
        return specific[name]
    if s.abbreviated:
        return "závěrka je ve zkráceném rozsahu"
    return "chybí vstupní údaj ve výkazech"


def _dscr_note(a: AnalysisResult, key: str) -> dict:
    """Explain scenarios that look identical to the base case, so the text does not call them suspicious."""
    base, v = a.sensitivity.get("dscr_base"), a.sensitivity.get(key)
    if key == "dscr_base" or base is None or v is None or fmt.num(base, 2) != fmt.num(v, 2):
        return {}
    if key == "dscr_conservative":
        return {"note": "krátkodobé bankovní úvěry jsou ve výkazech nulové, proto se shoduje se základním scénářem"}
    if key == "dscr_rate_plus_2":
        return {"note": "vliv vyšší sazby je menší než zobrazená přesnost (dvě desetinná místa)"}
    return {}


def _dscr_missing_reason(a: AnalysisResult, key: str) -> str:
    if key == "dscr_conservative" and a.sensitivity.get("dscr_base") is not None:
        return "krátkodobé bankovní úvěry nejsou ve výkazech uvedeny (zkrácená rozvaha)"
    return "chybí EBITDA nebo daň z příjmů"


def metric_item(a: AnalysisResult, name: str, year: int) -> dict:
    m = M.get(a.metrics, name, year)
    label = M.LABELS.get(name, name)
    item = fmt.metric_item(m if m and m.year == year else None, label,
                           _missing_reason(a, name, year))
    item["year"] = year
    if m and m.benchmark is not None:
        item["benchmark"] = fmt.metric_display(m.benchmark, m.unit)
        item["benchmark_ref"] = fmt.benchmark_tag((a.profile.nace_primary or "")[:2])
        item["vs_benchmark"] = {"above": "nad oborem", "within": "v pásmu oboru", "below": "pod oborem"}[m.vs_benchmark]
    return item


def years_used(a: AnalysisResult, n: int = 3) -> list[int]:
    return [s.year for s in a.statements[:n]]


def facts(a: AnalysisResult, data: DataResult, loan: LoanRequest) -> dict:
    p = a.profile
    last = a.statements[0]
    ys = years_used(a)
    ann = M.get(a.metrics, "annuity_annual")
    triggered = [s for s in a.signals if s.status == "triggered"]
    sig_order = {"high": 0, "medium": 1, "low": 2}
    triggered.sort(key=lambda s: sig_order[s.severity])
    z = in05_mod.zone(a.in05)
    age = (date.today() - p.founded).days // 365 if p.founded else None
    isir = data.isir
    return {
        "company": {
            "name": {"display": p.name, "ref": "[ARES]"}, "ico": {"display": p.ico, "ref": "[ARES]"},
            "legal_form": {"display": p.legal_form, "ref": "[ARES]"},
            "founded": {"display": f"{p.founded.day}. {p.founded.month}. {p.founded.year}" if p.founded else None,
                        "ref": "[ARES]", "missing_reason": "datum vzniku není v ARES"},
            "age_years": {"display": f"{age} let" if age is not None else None, "ref": "[ARES]"},
            "address": {"display": p.address, "ref": "[ARES]"},
            "nace_primary": {"display": p.nace_primary, "ref": "[ARES]",
                             "missing_reason": "převažující činnost není v ARES uvedena"},
            "statutory": {"display": p.statutory or None, "ref": "[ARES]",
                          "missing_reason": "statutární orgán není v ARES uveden"},
            "isir": {"display": {"none": "bez insolvenčního řízení", "found": "insolvenční řízení nalezeno",
                                 "unknown": "neověřeno"}[isir.status] if isir else None,
                     "proceedings": [f"{x.file_number}, {x.status or ''}".strip(", ") for x in (isir.proceedings if isir else [])],
                     "ref": "[ISIR]"},
        },
        "loan": {
            "amount": {"display": fmt.money(loan.amount), "ref": "[Vstup analytika]"},
            "purpose": {"display": loan.purpose, "ref": "[Vstup analytika]"},
            "years": {"display": f"{loan.years} let", "ref": "[Vstup analytika]"},
            "rate": {"display": f"{fmt.num(loan.rate_pct, 2)} % p. a.", "ref": "[Vstup analytika]"},
            "annuity_annual": {"display": fmt.money(ann.value) if ann else None, "ref": "[Výpočet: Roční anuita]"},
        },
        "years": ys,
        "metrics": {name: [metric_item(a, name, y) for y in ys] for name in TABLE_METRICS},
        "in05": {"display": fmt.metric_display(a.in05, "index"), "ref": "[Výpočet: IN05]",
                 "zone": in05_mod.ZONE_LABELS.get(z), "year": last.year}
                | ({} if a.in05 is not None else {"missing_reason": "chybí údaje z rozvahy nebo VZZ"}),
        "dscr": {k: {"label": SENS_LABELS[k], "display": fmt.metric_display(v, "x"), "ref": "[Výpočet: DSCR]"}
                    | ({} if v is not None else {"missing_reason": _dscr_missing_reason(a, k)})
                    | _dscr_note(a, k)
                 for k, v in a.sensitivity.items()},
        "min_dscr": {"display": f"{fmt.num(config.rules()['covenants']['min_dscr'], 1)}x", "ref": "[Výpočet: kovenant]"},
        "signals_triggered": [{"label": S.LABELS[s.code], "severity": SEVERITY_CZ[s.severity],
                               "evidence": s.evidence, "ref": _signal_ref(s.code, a)} for s in triggered],
        "signals_unknown": [{"label": S.LABELS[s.code], "reason": s.evidence}
                            for s in a.signals if s.status == "unknown"],
        "grade": {"display": a.grade, "points": scorecard.points_label(a.score_points), "ref": "[Výpočet: scorecard]",
                  "recommendation": scorecard.RECOMMENDATION[a.grade]}
                 | ({"note": a.grade_note} if a.grade_note else {}),
        "covenants": [{"text": c, "ref": "[Výpočet: kovenant]"} for c in a.covenants],
        "data_warnings": a.data_warnings,
    }


def _signal_ref(code: str, a: AnalysisResult) -> str:
    last = a.statements[0]
    if code == "negative_equity":
        return fmt.statement_tag(last, "equity")
    if code == "losses_two_years":
        return " ".join(fmt.statement_tag(s, "net_profit") for s in a.statements[:2])
    return {"insolvency": "[ISIR]", "young_company": "[ARES]",
            "late_or_missing_filing": "[Sbírka listin]"}.get(code, f"[Výpočet: {S.LABELS[code]}]")


# --- tables (code-generated Markdown) --------------------------------------------------------


def metrics_table(f: dict) -> str:
    ys = f["years"]
    head = "| Ukazatel | " + " | ".join(str(y) for y in ys) + " | Obor |"
    lines = [head, "|---|" + "---:|" * len(ys) + "---:|"]
    for name, items in f["metrics"].items():
        bench = items[0].get("benchmark") or "—"
        lines.append(f"| {items[0]['label']} | " + " | ".join(i["display"] or "—" for i in items) + f" | {bench} |")
    in05 = f["in05"]
    lines.append(f"| IN05 ({in05['year']}) | {in05['display'] or '—'} |" + " |" * (len(ys) - 1) + " — |")
    return "\n".join(lines)


def dscr_table(f: dict) -> str:
    lines = ["| Scénář | DSCR | Splňuje min. " + f["min_dscr"]["display"] + " |", "|---|---:|:---:|"]
    thr = config.rules()["covenants"]["min_dscr"]
    for k, item in f["dscr"].items():
        v = item["display"]
        ok = "—" if v is None else ("ano" if V.parse_number(v.rstrip("x"))[0] >= thr else "ne")
        lines.append(f"| {item['label']} | {v or '—'} | {ok} |")
    return "\n".join(lines)


def signals_table(a: AnalysisResult) -> str:
    lines = ["| Signál | Závažnost | Stav | Zdůvodnění |", "|---|---|---|---|"]
    order = {"triggered": 0, "unknown": 1, "ok": 2}
    for s in sorted(a.signals, key=lambda x: (order[x.status], x.severity != "high")):
        lines.append(f"| {S.LABELS[s.code]} | {SEVERITY_CZ[s.severity]} | {STATUS_CZ[s.status]} | {s.evidence} |")
    return "\n".join(lines)


# --- chapters --------------------------------------------------------------------------------


def chapter_payload(key: str, f: dict) -> dict:
    if key == "profile":
        return {"company": f["company"]}
    if key == "loan":
        return {"loan": f["loan"]}
    if key == "financials":
        return {"years": f["years"], "metrics": f["metrics"], "data_warnings": f["data_warnings"][:8]}
    if key == "debt_service":
        return {"dscr": f["dscr"], "min_dscr": f["min_dscr"], "loan": f["loan"]}
    if key == "risks":
        return {"signals_triggered": f["signals_triggered"], "signals_unknown": f["signals_unknown"],
                "in05": f["in05"]}
    if key == "covenants":
        return {"grade": f["grade"], "covenants": f["covenants"], "min_dscr": f["min_dscr"]}
    if key == "summary":
        key_m = {n: f["metrics"][n][0] for n in KEY_METRICS}
        return {"company": {k: f["company"][k] for k in ("name", "ico", "legal_form", "isir")},
                "loan": f["loan"], "grade": f["grade"], "top_signals": f["signals_triggered"][:3],
                "key_metrics": key_m, "in05": f["in05"], "dscr_base": f["dscr"]["dscr_base"]}
    raise KeyError(key)


@dataclass
class Chapter:
    number: int
    key: str
    title: str
    table: str = ""
    text: str = ""
    report: V.ValidationReport | None = None
    regenerated: bool = False


@dataclass
class Memo:
    chapters: list[Chapter] = field(default_factory=list)
    markdown: str = ""
    validation: dict = field(default_factory=dict)
    out_dir: Path | None = None


def write_chapter(num: int, key: str, title: str, prompt_name: str, payload: dict, table: str = "") -> Chapter:
    common = llm.load_prompt("memo_common")
    chapter_prompt = llm.load_prompt(prompt_name)
    ctx = json.dumps(payload, ensure_ascii=False, indent=1)
    base = f"{common}\n\n{chapter_prompt}\n\nPODKLADY (JSON):\n```json\n{ctx}\n```\n"
    if table:
        base += f"\nTABULKA (už je v memu, nepřepisuj ji):\n{table}\n"
    allowed = V.collect_allowed(payload) | V.collect_allowed(table)
    ch = Chapter(number=num, key=key, title=title, table=table)
    text = llm.call_text(base, label=f"memo {key}").strip()
    rep = V.validate(text, allowed)
    if not rep.ok:
        ch.regenerated = True
        retry = (base + "\nPŘEDCHOZÍ VERZE MĚLA TYTO CHYBY, OPRAV JE (použij jen čísla z podkladů a ke každé "
                 f"větě s číslem dej značku zdroje):\n{rep.errors_for_prompt()}\n")
        text = llm.call_text(retry, label=f"memo {key} (oprava)").strip()
        rep = V.validate(text, allowed)
        if rep.unverified:
            text = V.highlight_unverified(text, rep)
    ch.text, ch.report = text, rep
    return ch


def sources_chapter(a: AnalysisResult, data: DataResult, memo_chapters: list[Chapter]) -> str:
    lines = ["**Použité dokumenty**", ""]
    for dr in data.docs:
        d = dr.doc
        filed = f"{d.filed_on.day}. {d.filed_on.month}. {d.filed_on.year}" if d.filed_on else "—"
        if dr.extraction:
            lines.append(f"- {d.number}: {d.doc_type} (založeno {filed}), soubor `{dr.extraction.pdf}`, "
                         f"zpracováno {len(dr.extraction.pages_sent)} stran. Odkaz: {d.detail_url}")
        else:
            lines.append(f"- {d.number}: {d.doc_type} – nezpracováno ({dr.error})")
    checked = data.isir.checked_at if data.isir else None
    lines += ["", "**Rejstříky**", "", "- ARES (ekonomické subjekty, veřejný rejstřík, RES) – profil a statutáři.",
              f"- ISIR (insolvenční rejstřík) – stav: {data.isir.status if data.isir else 'neověřeno'}"
              + (f", ověřeno {checked}" if checked else "") + "."]
    if a.data_warnings:
        lines += ["", "**Upozornění ke kvalitě dat**", ""] + [f"- {w}" for w in a.data_warnings]
    unverified = [(c.title, u.text) for c in memo_chapters if c.report for u in c.report.unverified]
    if unverified:
        lines += ["", "**Neověřená čísla v textu** (zvýrazněna, nutná kontrola analytikem)", ""]
        lines += [f"- kapitola „{t}“: {n}" for t, n in unverified]
    meta = llm.usage.summary()
    lines += ["", f"Vygenerováno {datetime.now():%d. %m. %Y %H:%M}, model `{meta['model']}` "
              f"({meta['provider']}), verze promptů: " + ", ".join(f"{k} {v}" for k, v in meta["prompt_versions"].items())]
    return "\n".join(lines)


def assemble(a: AnalysisResult, chapters: list[Chapter]) -> str:
    p = a.profile
    out = [f"# Credit memo – {p.name} (IČO {p.ico})", "",
           "**NÁVRH – vygenerováno AI, vyžaduje kontrolu analytika**", "",
           f"Datum: {date.today().day}. {date.today().month}. {date.today().year} · "
           f"Stupeň rizika: **{a.grade}** · Doporučení: **{scorecard.RECOMMENDATION[a.grade]}**", ""]
    for ch in sorted(chapters, key=lambda c: c.number):
        out += [f"## {ch.number}. {ch.title}", ""]
        if ch.table:
            out += [ch.table, ""]
        if ch.text:
            out += [ch.text, ""]
    return "\n".join(out)


def generate(a: AnalysisResult, data: DataResult, loan: LoanRequest, *, out_dir: Path | None = None,
             progress: Callable[[str], None] = lambda _: None) -> Memo:
    f = facts(a, data, loan)
    tables = {"financials": metrics_table(f), "debt_service": dscr_table(f), "risks": signals_table(a)}
    chapters: list[Chapter] = []
    for num, key, title, prompt in CHAPTERS:
        if key in ("summary", "sources"):
            continue
        progress(f"Kapitola {num}: {title}")
        chapters.append(write_chapter(num, key, title, prompt, chapter_payload(key, f), tables.get(key, "")))
    progress("Kapitola 1: Shrnutí a doporučení")
    chapters.append(write_chapter(1, "summary", "Shrnutí a doporučení", "memo_summary", chapter_payload("summary", f)))
    chapters.append(Chapter(number=8, key="sources", title="Zdroje a kvalita dat",
                            text=sources_chapter(a, data, chapters)))
    memo = Memo(chapters=chapters, markdown=assemble(a, chapters))

    out_dir = out_dir or config.RUNS_DIR / a.profile.ico / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "memo.md").write_text(memo.markdown, encoding="utf-8")
    memo.validation = V.save(out_dir / "validation.json", {c.key: c.report for c in chapters if c.report})
    (out_dir / "metrics.json").write_text(a.model_dump_json(indent=1), encoding="utf-8")
    from cmc.memo.export_docx import export
    export(memo.markdown, out_dir / "memo.docx", model=llm.usage.summary()["model"])
    llm.write_run_meta(out_dir / "run_meta.json", {"ico": a.profile.ico, "loan": loan.model_dump(),
                                                   "grade": a.grade, "validation": memo.validation})
    memo.out_dir = out_dir
    return memo
