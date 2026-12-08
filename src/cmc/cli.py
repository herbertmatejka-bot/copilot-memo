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
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if args.cmd == "fetch":
        res = fetch_company(args.ico, years=args.years, refresh=args.refresh)
        _print_fetch(res)
        return 0 if res.ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
