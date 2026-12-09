"""Command-line interface. `run` (full memo) is added in later phases."""
from __future__ import annotations

import argparse
import logging
import sys

from cmc.fetch import fetch_company


def _print_fetch(res) -> None:
    p = res.profile
    print(f"IČO {res.ico}: {p.name if p else '—'}")
    if p:
        print(f"  {p.legal_form}, založena {p.founded}, NACE {', '.join(p.nace[:5])}")
        for s in p.statutory:
            print(f"  statutár: {s}")
    if res.isir:
        print(f"  ISIR: {res.isir.status} ({len(res.isir.proceedings)} řízení)")
    for doc in res.statements:
        files = res.files.get(doc.number, [])
        print(f"  {doc.years} {doc.doc_type[:60]} | založeno {doc.filed_on} | {len(files)} soubor(ů)")
    for e in res.errors:
        print(f"  ! {e}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cmc", description="Credit Memo Copilot")
    sub = parser.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="stáhne ARES, ISIR a účetní závěrky do cache")
    f.add_argument("--ico", required=True)
    f.add_argument("--years", type=int, default=3)
    f.add_argument("--refresh", action="store_true", help="ignorovat cache")
    r = sub.add_parser("run", help="kompletní běh: data, analýza, credit memo (MD, DOCX)")
    r.add_argument("--ico", required=True)
    r.add_argument("--amount", type=float, required=True, help="částka úvěru v tis. Kč")
    r.add_argument("--purpose", default="provozní úvěr")
    r.add_argument("--years", type=int, required=True, help="splatnost v letech")
    r.add_argument("--rate", type=float, required=True, help="úroková sazba v %% p. a.")
    r.add_argument("--pdf", action="append", default=[], help="ručně dodaná závěrka (lze opakovat)")
    r.add_argument("--no-registry", action="store_true", help="nestahovat ze Sbírky listin (jen --pdf / cache)")
    r.add_argument("--statement-years", type=int, default=3)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if args.cmd == "fetch":
        res = fetch_company(args.ico, years=args.years, refresh=args.refresh)
        _print_fetch(res)
        return 0 if res.ok else 1
    if args.cmd == "run":
        return _run(args)
    return 2


def _run(args) -> int:
    from pathlib import Path

    from cmc import pipeline
    from cmc.analytics import scorecard
    from cmc.memo import generate
    from cmc.models import LoanRequest

    uploads = [(Path(p).name, Path(p).read_bytes()) for p in args.pdf]
    data = pipeline.gather(args.ico, years=args.statement_years, uploads=uploads,
                           use_registry=not args.no_registry, progress=lambda m: print(f"· {m}"))
    for e in data.errors:
        print(f"! {e}")
    loan = LoanRequest(amount=args.amount, purpose=args.purpose, years=args.years, rate_pct=args.rate)
    analysis = pipeline.analyze(data, loan)
    if analysis is None:
        print("Analýzu nelze provést: nejsou k dispozici vytěžené výkazy (zkuste --pdf).")
        return 1
    print(f"Stupeň rizika {analysis.grade} ({scorecard.points_label(analysis.score_points)})")
    memo = generate.generate(analysis, data, loan, progress=lambda m: print(f"· {m}"))
    v = memo.validation
    print(f"Memo: {memo.out_dir / 'memo.md'}")
    print(f"DOCX: {memo.out_dir / 'memo.docx'}")
    print(f"Validace: {v['verified']}/{v['numbers']} čísel ověřeno, neověřeno {v['unverified']}, "
          f"vět bez citace {v['sentences_without_citation']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
