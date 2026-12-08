"""Prefetch ARES, ISIR and Sbírka listin PDFs for the sample companies into data/cache/.

Usage: uv run python scripts/prefetch.py [--csv data/sample/companies.csv] [--refresh]
Writes data/cache/prefetch_report.json. Acceptance (phase 1): >= 10 of 12 companies OK.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from pathlib import Path

from cmc import config
from cmc.fetch import fetch_company


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(config.ROOT / "data" / "sample" / "companies.csv"))
    ap.add_argument("--years", type=int, default=3)
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    with open(args.csv, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r.get("ico", "").strip()]
    if not rows:
        print(f"{args.csv} neobsahuje žádné firmy (vyplňte sloupec ico).")
        return 1

    report = []
    for row in rows:
        res = fetch_company(row["ico"], years=args.years, refresh=args.refresh)
        n_pdf = sum(p.suffix.lower() == ".pdf" for ps in res.files.values() for p in ps)
        n_xml = sum(p.suffix.lower() == ".xml" for ps in res.files.values() for p in ps)
        report.append({
            "ico": res.ico,
            "name": res.profile.name if res.profile else row.get("name"),
            "ok": res.ok,
            "isir": res.isir.status if res.isir else None,
            "years": [d.years for d in res.statements],
            "pdf": n_pdf,
            "xml": n_xml,
            "errors": res.errors,
        })
        mark = "OK " if res.ok else "ERR"
        print(f"{mark} {res.ico} {report[-1]['name'] or ''}: roky {report[-1]['years']}, "
              f"PDF {n_pdf}, XML {n_xml}, ISIR {report[-1]['isir']}")
        for e in res.errors:
            print(f"     ! {e}")

    ok = sum(r["ok"] for r in report)
    print(f"\nHotovo: {ok}/{len(report)} firem připraveno.")
    out = config.CACHE_DIR / "prefetch_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
