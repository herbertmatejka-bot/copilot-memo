"""One cheap call to verify the configured LLM provider: structured output + PDF input.

Usage: uv run python scripts/llm_smoke.py [path/to/statement.pdf]
"""
from __future__ import annotations

import sys
from pathlib import Path

from pydantic import BaseModel

from cmc import config, llm


class Probe(BaseModel):
    company_name: str | None
    fiscal_year: int | None
    page_count_guess: int | None


def main() -> int:
    pdf = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if pdf is None:
        found = sorted(config.CACHE_DIR.glob("*/sl/*/*.pdf"), key=lambda p: p.stat().st_size)
        pdf = found[0] if found else None
    print(f"provider={config.provider()} model={config.model_name()} pdf={pdf}")
    out = llm.call_structured(
        "Z přiloženého dokumentu vyčti název účetní jednotky a účetní období (rok). "
        "Pokud údaj nenajdeš, vrať null.",
        Probe, pdf_bytes=pdf.read_bytes() if pdf else None, label="smoke",
    )
    print(out)
    print(llm.usage.summary()["calls"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
