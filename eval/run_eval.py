"""Phase 6 evaluation: eval/results.md + eval/results.csv from runs/sample_results.json
(created by scripts/run_sample.py) and eval/human_scores.csv (manual ratings, optional).

Metrics (plan ch. 7): extraction accuracy (text PDFs vs scans), identity pass rate, number fidelity,
citation coverage, robustness, efficiency, human ratings.
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "runs" / "sample_results.json"
HUMAN = ROOT / "eval" / "human_scores.csv"
MODEL = ROOT / "eval" / "model_scores.csv"  # LLM-as-judge, reported separately from human ratings
OUT_MD = ROOT / "eval" / "results.md"
OUT_CSV = ROOT / "eval" / "results.csv"
CRITERIA = ["spravnost", "uplnost", "srozumitelnost", "pouzitelnost"]


def pct(a: float, b: float) -> str:
    return f"{a / b:.1%}" if b else "—"


def read_scores(path: Path) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {c: [] for c in CRITERIA}
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                for c in CRITERIA:
                    try:
                        out[c].append(float(row[c]))
                    except (KeyError, ValueError, TypeError):
                        pass  # empty cell = not rated yet
    return out


def main() -> int:
    if not RESULTS.exists():
        print("Chybí runs/sample_results.json – nejdřív spusťte scripts/run_sample.py")
        return 1
    res = json.loads(RESULTS.read_text(encoding="utf-8"))
    in_scope = [r for r in res if "mimo rozsah" not in (r.get("failure") or "")]

    acc = {"text": [0, 0], "scan": [0, 0]}  # ok, total
    for r in res:
        for p in r.get("accuracy", []):
            k = "scan" if p["scan"] else "text"
            acc[k][0] += p["ok"]
            acc[k][1] += p["ok"] + p["wrong"] + p["missing"]
    all_ok, all_n = acc["text"][0] + acc["scan"][0], acc["text"][1] + acc["scan"][1]

    chk_ok = sum(r.get("checks_passed", 0) for r in res)
    chk_n = sum(r.get("checks_total", 0) for r in res)
    numbers = sum((r.get("validation") or {}).get("numbers", 0) for r in res)
    verified = sum((r.get("validation") or {}).get("verified", 0) for r in res)
    no_cite = sum((r.get("validation") or {}).get("sentences_without_citation", 0) for r in res)
    sentences_with_numbers = sum((r.get("validation") or {}).get("sentences_with_numbers", 0) for r in res)
    cited_sentences = sentences_with_numbers - no_cite
    done = [r for r in in_scope if r.get("stage") == "done"]
    secs = [r["seconds"] for r in done]
    costs = [r["cost_usd"] for r in done]
    failures: dict[str, int] = {}
    for r in in_scope:
        if r.get("failure"):
            k = r["failure"].split(":")[0]
            failures[k] = failures.get(k, 0) + 1

    human = read_scores(HUMAN)
    model = read_scores(MODEL)

    rows = [
        ("Přesnost extrakce – celkem", pct(all_ok, all_n), f"{all_ok}/{all_n} polí, tolerance 1 tis. Kč vs XML"),
        ("Přesnost extrakce – textová PDF", pct(*acc["text"]), f"{acc['text'][0]}/{acc['text'][1]} polí"),
        ("Přesnost extrakce – skeny", pct(*acc["scan"]), f"{acc['scan'][0]}/{acc['scan'][1]} polí"),
        ("Pass rate účetních identit", pct(chk_ok, chk_n), f"{chk_ok}/{chk_n} let"),
        ("Věrnost čísel v memo", pct(verified, numbers), f"{verified}/{numbers} čísel ověřeno validátorem"),
        ("Pokrytí citacemi", pct(cited_sentences, sentences_with_numbers),
         f"{no_cite} vět s číslem bez značky zdroje"),
        ("Robustnost", pct(len(done), len(in_scope)), f"{len(done)}/{len(in_scope)} firem v rozsahu doběhlo"
         + (" · selhání: " + ", ".join(f"{k} ({v})" for k, v in failures.items()) if failures else "")),
        ("Efektivita – medián doby", f"{statistics.median(secs):.0f} s" if secs else "—", "na jedno memo v tomto běhu (extrakce z cache se nepočítá)"),
        ("Efektivita – medián ceny", f"${statistics.median(costs):.2f}" if costs else "—",
         "API zaplacené v tomto běhu; extrakce načtená z cache = 0 $, plná cena memo od nuly je vyšší"),
    ]
    for c in CRITERIA:
        vals = human[c]
        rows.append((f"Ruční hodnocení – {c}", f"{statistics.mean(vals):.2f} / 5" if vals else "—",
                     f"n = {len(vals)}" if vals else "doplňte eval/human_scores.csv"))
    for c in CRITERIA:
        vals = model[c]
        if vals:
            rows.append((f"Hodnocení modelem (LLM) – {c}", f"{statistics.mean(vals):.2f} / 5",
                         f"n = {len(vals)}, eval/model_scores.csv; není ruční hodnocení"))

    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["metrika", "hodnota", "poznamka"])
        w.writerows(rows)
    md = [f"# Evaluace Credit Memo Copilot ({datetime.now():%d. %m. %Y})", "",
          f"Vzorek: {len(res)} firem, z toho {len(in_scope)} v rozsahu nástroje. Zdroj: `runs/sample_results.json`.", "",
          "| Metrika | Hodnota | Poznámka |", "|---|---:|---|"] + [f"| {a} | {b} | {c} |" for a, b, c in rows]
    md += ["", "Přesnost extrakce se měří jen u závěrek podaných přes daňový portál, kde je ve Sbírce listin "
           "i strukturované XML (ground truth: `data/ground_truth/gt.csv`)."]
    notes = ROOT / "eval" / "manual_notes.md"  # hand-written context, e.g. full uncached cost
    if notes.exists():
        md += ["", notes.read_text(encoding="utf-8").strip()]
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows console is cp1250
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
