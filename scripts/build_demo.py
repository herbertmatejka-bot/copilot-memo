"""Build read-only demo snapshots into data/demo/ from the local cache and runs/.

Usage: uv run python scripts/build_demo.py [--csv data/sample/companies.csv]

Runs in demo mode itself (CMC_DEMO=1), so it never calls the LLM or the network: whatever is not
already cached ends up as an error in the snapshot, exactly as the public demo would show it.
The newest memo of each company (runs/{ico}/*/memo.md) is copied alongside.
"""
from __future__ import annotations

import argparse
import csv
import logging
import os
import sys

os.environ["CMC_DEMO"] = "1"

from cmc import config, demo, pipeline, run_history  # noqa: E402
from cmc.sources import ares  # noqa: E402


def newest_memo(ico: str):
    runs = sorted((p for p in (config.RUNS_DIR / ico).glob("*") if (p / "memo.md").exists()), reverse=True) \
        if (config.RUNS_DIR / ico).exists() else []
    return runs[0] if runs else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(config.ROOT / "data" / "sample" / "companies.csv"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.ERROR)
    with open(args.csv, encoding="utf-8") as f:
        companies = [r for r in csv.DictReader(f) if r.get("ico", "").strip()]
    for row in companies:
        ico = ares.normalize_ico(row["ico"])
        if not (config.CACHE_DIR / ico / "ares.json").exists():
            print(f"skip   {ico} {row['name'][:40]:40} (není v cache)")
            continue
        data = pipeline.gather(ico)
        # no statements (e.g. IFRS, out of scope) -> no analysis, so an older memo must not be shown
        memo_dir = newest_memo(ico) if data.statements else None
        demo.save(data, memo_dir, runs=run_history.history(ico))
        years = ",".join(str(s.year) for s in data.statements) or "—"
        print(f"ok     {ico} {row['name'][:40]:40} roky={years:20} memo={'ano' if memo_dir else 'ne'}")
    size = sum(p.stat().st_size for p in config.DEMO_DIR.rglob("*") if p.is_file())
    print(f"\n{config.DEMO_DIR}: {size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
