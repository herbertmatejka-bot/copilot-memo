# Evaluace Credit Memo Copilot (09. 12. 2026)

Vzorek: 13 firem, z toho 12 v rozsahu nástroje. Zdroj: `runs/sample_results.json`.

| Metrika | Hodnota | Poznámka |
|---|---:|---|
| Přesnost extrakce – celkem | 100.0% | 1220/1220 polí, tolerance 1 tis. Kč vs XML |
| Přesnost extrakce – textová PDF | 100.0% | 1220/1220 polí |
| Přesnost extrakce – skeny | — | 0/0 polí |
| Pass rate účetních identit | 91.7% | 44/48 let |
| Věrnost čísel v memo | 100.0% | 947/947 čísel ověřeno validátorem |
| Pokrytí citacemi | 99.6% | 2 vět s číslem bez značky zdroje |
| Robustnost | 100.0% | 12/12 firem v rozsahu doběhlo |
| Efektivita – medián doby | 62 s | na jedno memo v tomto běhu (extrakce z cache se nepočítá) |
| Efektivita – medián ceny | $0.11 | API zaplacené v tomto běhu; extrakce načtená z cache = 0 $, plná cena memo od nuly je vyšší |
| Ruční hodnocení – spravnost | — | doplňte eval/human_scores.csv |
| Ruční hodnocení – uplnost | — | doplňte eval/human_scores.csv |
| Ruční hodnocení – srozumitelnost | — | doplňte eval/human_scores.csv |
| Ruční hodnocení – pouzitelnost | — | doplňte eval/human_scores.csv |

Přesnost extrakce se měří jen u závěrek podaných přes daňový portál, kde je ve Sbírce listin i strukturované XML (ground truth: `data/ground_truth/gt.csv`).
