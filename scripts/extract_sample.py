"""Phase 2 run: extract statements for all sample companies, check identities, compare with XML.

Usage: uv run python scripts/extract_sample.py [--csv ...] [--workers 4] [--only ICO,ICO]
Writes data/cache/{ico}/extraction_{year}.json, data/cache/{ico}/extraction_checks.json,
runs/extraction/report.md, runs/extraction/statements.csv, runs/extraction/run_meta.json.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from cmc import config, llm
from cmc.extraction import checks, llm_extract, xml_statements
from cmc.extraction.fields import FIELD_NAMES
from cmc.models import Statement
from cmc.sources import ares, isir, sbirka_listin as sl

OUT_DIR = config.RUNS_DIR / "extraction"
KEY = ["revenue_products_services", "revenue_goods", "operating_profit", "net_profit",
       "total_assets", "equity", "bank_loans_long", "bank_loans_short"]


def fmt(x):
    if x is None:
        return "—"
    return f"{x:,.0f}".replace(",", " ")


def doc_ground_truth(paths):
    """Statements from the tax-portal XML filed in the same document (both columns)."""
    for p in paths:
        if p.suffix.lower() == ".xml":
            parsed = xml_statements.parse_file(p)
            if parsed:
                return {s.year: s for s in parsed}
    return {}


def compare(llm_s: Statement, gt_s: Statement):
    ok = wrong = missing = 0
    errors = []
    for f in FIELD_NAMES:
        g, v = getattr(gt_s, f), getattr(llm_s, f)
        if g is None:
            continue
        if v is None:
            if abs(g) < 0.5:
                continue  # zero row omitted by the model = fine
            missing += 1
            errors.append(f"{f}: chybí (XML {fmt(g)})")
        elif abs(v - g) <= max(1.0, 0.005 * abs(g)):
            ok += 1
        else:
            wrong += 1
            errors.append(f"{f}: {fmt(v)} vs XML {fmt(g)}")
    return ok, wrong, missing, errors


def process(row):
    ico = ares.normalize_ico(row["ico"])
    res = {"ico": ico, "name": row["name"], "note": row.get("note", ""), "statements": [], "checks": [],
           "warnings": [], "docs": [], "gt_pairs": [], "error": None}
    try:
        profile = ares.get_profile(ico)
        res["name"] = profile.name
        res["isir"] = isir.check(ico).status
        docs = sl.pick_financial_statements(sl.list_documents(ico), years=3)
        files = {d.number: sl.download(ico, d) for d in docs}
        exts = []
        for d in docs:
            try:
                ext = llm_extract.extract_document(ico, d, files[d.number])
            except Exception as exc:  # keep other documents of the company
                res["warnings"].append(f"{d.number}: extrakce selhala – {type(exc).__name__}: {str(exc)[:160]}")
                res["error"] = "část listin nezpracována (viz varování)"
                continue
            if ext is None:
                kinds = sorted({p.suffix for p in files[d.number]})
                res["warnings"].append(f"{d.number}: žádné PDF ke zpracování (soubory: {', '.join(kinds) or '—'})")
                continue
            exts.append(ext)
            gt = doc_ground_truth(files[d.number])
            for st in ext.statements:
                if st.year in gt:
                    res["gt_pairs"].append((d.number, st, gt[st.year]))
            res["docs"].append({"number": d.number, "years": d.years, "pdf": ext.pdf,
                                "pages_sent": len(ext.pages_sent), "framework": ext.output.framework,
                                "consolidated": ext.output.consolidated, "unit": ext.output.unit})
            res["warnings"] += ext.warnings
        stmts, merge_warn = llm_extract.merge_years(exts)
        res["warnings"] += merge_warn
        res["statements"] = stmts
        res["checks"] = [checks.check_statement(s) for s in stmts]
        llm_extract.save_statements(ico, stmts)
        (config.company_cache_dir(ico) / "extraction_checks.json").write_text(
            json.dumps([c.model_dump() for c in res["checks"]], ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as exc:
        res["error"] = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
    print(f"{'ERR' if res['error'] else 'OK '} {ico} {res['name']}: {len(res['statements'])} let", flush=True)
    return res


def report(results):
    lines = [f"# Extrakce výkazů – vzorek ({datetime.now():%d. %m. %Y %H:%M})", "",
             f"Model: `{config.model_name()}` přes `{config.provider()}`. Částky v tis. Kč.", ""]
    total_ok = total_wrong = total_missing = 0
    years_checked = years_passed = 0
    summary = ["| Firma | IČO | Roky | Identity | Shoda s XML | Poznámka |", "|---|---|---|---|---|---|"]
    detail = []
    for r in results:
        passed = sum(c.passed for c in r["checks"])
        years_checked += len(r["checks"])
        years_passed += passed
        acc = "—"
        comp_lines = []
        if r["gt_pairs"]:
            o = w = m = 0
            for number, s, g in r["gt_pairs"]:
                ok, wrong, missing, errs = compare(s, g)
                o, w, m = o + ok, w + wrong, m + missing
                comp_lines += [f"  - {number}, sloupec {s.year}: {e}" for e in errs]
            total_ok, total_wrong, total_missing = total_ok + o, total_wrong + w, total_missing + m
            if o + w + m:
                acc = f"{o}/{o + w + m} polí ({o / (o + w + m):.0%})"
        yrs = ", ".join(str(s.year) for s in r["statements"]) or "—"
        status = r["error"] or ("" if r["statements"] else "bez výkazů")
        summary.append(f"| {r['name']} | {r['ico']} | {yrs} | {passed}/{len(r['checks'])} | {acc} | {status} |")

        detail += [f"## {r['name']} ({r['ico']})", "", f"_{r['note']}_", ""]
        if r["error"]:
            detail += [f"**Chyba:** {r['error']}", ""]
        for d in r["docs"]:
            detail.append(f"- Listina {d['number']} {d['years']}: `{d['pdf']}`, odesláno {d['pages_sent']} str., "
                          f"{d['framework']}, jednotka {d['unit']}{', konsolidovaná' if d['consolidated'] else ''}")
        if r["statements"]:
            ys = r["statements"]
            detail += ["", "| Položka | " + " | ".join(str(s.year) for s in ys) + " |",
                       "|---|" + "---:|" * len(ys)]
            for f in KEY:
                detail.append(f"| {f} | " + " | ".join(fmt(getattr(s, f)) for s in ys) + " |")
            detail.append("| identity | " + " | ".join("✅" if c.passed else "❌" for c in r["checks"]) + " |")
        fails = [f"  - {c.year}: {x}" for c in r["checks"] for x in c.failures]
        if fails:
            detail += ["", "Nesplněné identity:"] + fails
        if comp_lines:
            detail += ["", "Rozdíly proti XML:"] + comp_lines
        if r["warnings"]:
            detail += ["", "Varování:"] + [f"  - {w}" for w in r["warnings"]]
        detail.append("")
    n = total_ok + total_wrong + total_missing
    meta = llm.usage.summary()
    lines += [f"- Roky s výkazy: {years_checked}, identity splněny: {years_passed} ({years_passed / max(years_checked, 1):.0%})",
              f"- Shoda s XML (ground truth): {total_ok}/{n} polí ({total_ok / max(n, 1):.1%}), "
              f"špatně {total_wrong}, chybí {total_missing}",
              f"- LLM volání: {len(meta['calls'])}, tokeny {meta['total_input_tokens']:,} in / "
              f"{meta['total_output_tokens']:,} out, cena ${meta['total_cost_usd']:.2f} (nová volání, bez cache)",
              "", *summary, "", *detail]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(config.ROOT / "data" / "sample" / "companies.csv"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    with open(args.csv, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r.get("ico", "").strip()]
    if args.only:
        wanted = {ares.normalize_ico(x) for x in args.only.split(",")}
        rows = [r for r in rows if ares.normalize_ico(r["ico"]) in wanted]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(process, rows))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "report.md").write_text(report(results), encoding="utf-8")
    with open(OUT_DIR / "statements.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ico", "name", "year", "period_end", "abbreviated", *FIELD_NAMES])
        for r in results:
            for s in r["statements"]:
                w.writerow([r["ico"], r["name"], s.year, s.period_end, s.abbreviated,
                            *[getattr(s, fn) for fn in FIELD_NAMES]])
    llm.write_run_meta(OUT_DIR / "run_meta.json", {"companies": len(results)})
    print(f"\nReport: {OUT_DIR / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
