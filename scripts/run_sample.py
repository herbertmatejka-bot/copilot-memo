"""Phase 5: run the full pipeline on the sample and write runs/sample_report.md.

Usage: uv run python scripts/run_sample.py [--csv ...] [--no-memo] [--amount 5000 --years 5 --rate 6.5]
Also writes runs/sample_results.json (input for eval/run_eval.py) and data/ground_truth/gt.csv
(ground truth from tax-portal XML, current-period columns only).
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
import time
from datetime import datetime

from cmc import config, llm, pipeline, run_history
from cmc.extraction.fields import FIELD_NAMES
from cmc.extraction.llm_extract import inspect_pdf
from cmc.models import LoanRequest
from cmc.sources import ares

TOL = 1.0  # tis. Kč (plan: |difference| <= 1 tis. Kč)


def failure_category(data: pipeline.DataResult) -> str | None:
    if data.errors and data.profile is None:
        return "ARES / neplatné IČO"
    errs = " ".join(dr.error or "" for dr in data.docs)
    if not data.statements:
        if "ESEF" in errs or "IFRS" in errs:
            return "mimo rozsah (ESEF / IFRS)"
        if any(k in errs for k in ("401", "402", "403", "limit", "expired")):
            return "API klíč (vypršel / limit)"
        if "žádné čitelné PDF" in errs:
            return "bez čitelného PDF"
        if any("Sbírka listin" in e for e in data.errors):
            return "Sbírka listin nedostupná"
        return "extrakce bez výsledku"
    return None


def accuracy_pairs(data: pipeline.DataResult) -> list[dict]:
    """Per filing: LLM statement vs XML of the same filing, both columns."""
    out = []
    for dr in data.docs:
        if not dr.extraction or not dr.ground_truth:
            continue
        pdf = next((p for p in dr.files if p.name == dr.extraction.pdf), None)
        is_scan = inspect_pdf(pdf).is_scan if pdf else False
        for s in dr.extraction.statements:
            g = dr.ground_truth.get(s.year)
            if g is None:
                continue
            ok = wrong = missing = 0
            for f in FIELD_NAMES:
                gv, v = getattr(g, f), getattr(s, f)
                if gv is None or (v is None and abs(gv) < 0.5):
                    continue
                if v is None:
                    missing += 1
                elif abs(v - gv) <= TOL:
                    ok += 1
                else:
                    wrong += 1
            out.append({"doc": dr.doc.number, "year": s.year, "scan": is_scan,
                        "ok": ok, "wrong": wrong, "missing": missing})
    return out


def ground_truth_rows(ico: str, data: pipeline.DataResult) -> list[dict]:
    rows = []
    for dr in data.docs:
        if not dr.ground_truth:
            continue
        current = max(dr.ground_truth)
        g = dr.ground_truth[current]
        for f in FIELD_NAMES:
            if getattr(g, f) is not None:
                rows.append({"ico": ico, "year": current, "field": f, "value": getattr(g, f), "source": dr.doc.number})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(config.ROOT / "data" / "sample" / "companies.csv"))
    ap.add_argument("--no-memo", action="store_true")
    ap.add_argument("--amount", type=float, default=5000)
    ap.add_argument("--years", type=int, default=5)
    ap.add_argument("--rate", type=float, default=6.5)
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    loan = LoanRequest(amount=args.amount, purpose="provozní úvěr", years=args.years, rate_pct=args.rate)
    with open(args.csv, encoding="utf-8") as f:
        companies = [r for r in csv.DictReader(f) if r.get("ico", "").strip()]

    results, gt = [], []
    for row in companies:
        ico = ares.normalize_ico(row["ico"])
        llm.reset_usage()
        t0 = time.monotonic()
        rec = {"ico": ico, "name": row["name"], "note": row.get("note", ""), "stage": "data"}
        try:
            data = pipeline.gather(ico)
            rec["years"] = [s.year for s in data.statements]
            rec["checks_passed"] = sum(c.passed for c in data.checks)
            rec["checks_total"] = len(data.checks)
            rec["accuracy"] = accuracy_pairs(data)
            rec["failure"] = failure_category(data)
            rec["audit"] = data.audit
            gt += ground_truth_rows(ico, data)
            rec["stage"] = "analysis"
            a = pipeline.analyze(data, loan)
            if a is not None:
                rec["grade"], rec["points"] = a.grade, a.score_points
                rec["triggered"] = [s.code for s in a.signals if s.status == "triggered"]
                rec["unknown"] = [s.code for s in a.signals if s.status == "unknown"]
                if not args.no_memo:
                    rec["stage"] = "memo"
                    memo = pipeline_memo(a, data, loan)
                    rec["validation"] = memo.validation
                    rec["memo_dir"] = str(memo.out_dir)
                rec["stage"] = "done"
        except Exception as exc:
            rec["failure"] = rec.get("failure") or f"chyba ve fázi {rec['stage']}: {type(exc).__name__}"
            rec["error"] = str(exc)[:300]
        rec["seconds"] = round(time.monotonic() - t0, 1)
        rec["cost_usd"] = llm.usage.summary()["total_cost_usd"]
        if not rec.get("memo_dir"):  # memo generation records its own run; keep paid extraction too
            run_history.record(ico, llm.usage.summary()["calls"], {"failure": rec.get("failure")})
        results.append(rec)
        print(f"{rec['stage']:8} {ico} {rec['name'][:40]:40} grade={rec.get('grade', '—')} "
              f"{rec.get('failure') or ''}", flush=True)

    config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    (config.RUNS_DIR / "sample_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1,
                                                                    default=str), encoding="utf-8")
    gt_path = config.ROOT / "data" / "ground_truth" / "gt.csv"
    gt_path.parent.mkdir(parents=True, exist_ok=True)
    with open(gt_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["ico", "year", "field", "value", "source"])
        w.writeheader()
        w.writerows(gt)
    (config.RUNS_DIR / "sample_report.md").write_text(report(results, loan), encoding="utf-8")
    print(f"\nReport: {config.RUNS_DIR / 'sample_report.md'}")
    return 0


def pipeline_memo(a, data, loan):
    from cmc.memo import generate
    return generate.generate(a, data, loan)


def report(results: list[dict], loan: LoanRequest) -> str:
    done = [r for r in results if r["stage"] == "done"]
    lines = [f"# Běh na vzorku ({datetime.now():%d. %m. %Y %H:%M})", "",
             f"Úvěr pro všechny firmy: {loan.amount:g} tis. Kč, {loan.years} let, {loan.rate_pct:g} % p. a. "
             f"Model `{config.model_name()}` ({config.provider()}).", "",
             f"Pipeline doběhla do konce u **{len(done)} z {len(results)}** firem.", "",
             "| Firma | IČO | Roky | Identity | Stupeň | Spuštěné signály | Ověřená čísla | Doba | Cena | Selhání |",
             "|---|---|---|---|---|---|---|---:|---:|---|"]
    for r in results:
        v = r.get("validation") or {}
        ver = f"{v.get('verified', 0)}/{v.get('numbers', 0)}" if v else "—"
        lines.append(
            f"| {r['name']} | {r['ico']} | {', '.join(map(str, r.get('years', []))) or '—'} | "
            f"{r.get('checks_passed', 0)}/{r.get('checks_total', 0)} | {r.get('grade', '—')} | "
            f"{len(r.get('triggered', []))} | {ver} | {r['seconds']} s | ${r['cost_usd']:.2f} | {r.get('failure') or ''} |")
    cats: dict[str, list[str]] = {}
    for r in results:
        if r.get("failure"):
            cats.setdefault(r["failure"].split(":")[0], []).append(r["name"])
    if cats:
        lines += ["", "## Kategorie selhání", ""] + [f"- **{k}**: {', '.join(v)}" for k, v in cats.items()]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
