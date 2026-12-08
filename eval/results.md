# Evaluace Credit Memo Copilot (08. 12. 2026)

Vzorek: 13 firem, z toho 12 v rozsahu nástroje. Zdroj: `runs/sample_results.json`.

| Metrika | Hodnota | Poznámka |
|---|---:|---|
| Přesnost extrakce – celkem | 100.0% | 389/389 polí, tolerance 1 tis. Kč vs XML |
| Přesnost extrakce – textová PDF | 100.0% | 389/389 polí |
| Přesnost extrakce – skeny | — | 0/0 polí |
| Pass rate účetních identit | 94.7% | 18/19 let |
| Věrnost čísel v memo | — | 0/0 čísel ověřeno validátorem |
| Pokrytí citacemi | — | 0 vět s číslem bez značky zdroje |
| Robustnost | 58.3% | 7/12 firem v rozsahu doběhlo · selhání: API klíč (vypršel / limit) (5) |
| Efektivita – medián doby | 1 s | na jedno memo |
| Efektivita – medián ceny | $0.00 | API na jedno memo (včetně extrakce, bez cache) |
| Ruční hodnocení – spravnost | — | doplňte eval/human_scores.csv |
| Ruční hodnocení – uplnost | — | doplňte eval/human_scores.csv |
| Ruční hodnocení – srozumitelnost | — | doplňte eval/human_scores.csv |
| Ruční hodnocení – pouzitelnost | — | doplňte eval/human_scores.csv |

Přesnost extrakce se měří jen u závěrek podaných přes daňový portál, kde je ve Sbírce listin i strukturované XML (ground truth: `data/ground_truth/gt.csv`).
