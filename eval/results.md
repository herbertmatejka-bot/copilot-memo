# Evaluace Credit Memo Copilot (09. 12. 2026)

Vzorek: 13 firem, z toho 11 v rozsahu nástroje. Zdroj: `runs/sample_results.json`.

| Metrika | Hodnota | Poznámka |
|---|---:|---|
| Přesnost extrakce – celkem | 100.0% | 1220/1220 polí, tolerance 1 tis. Kč vs XML |
| Přesnost extrakce – textová PDF | 100.0% | 1220/1220 polí |
| Přesnost extrakce – skeny | — | 0/0 polí |
| Pass rate účetních identit | 93.2% | 41/44 let |
| Věrnost čísel v memo | 100.0% | 885/885 čísel ověřeno validátorem |
| Pokrytí citacemi | 100.0% | 0 vět s číslem bez značky zdroje |
| Robustnost | 100.0% | 11/11 firem v rozsahu doběhlo |
| Efektivita – medián doby | 60 s | na jedno memo v tomto běhu (extrakce z cache se nepočítá) |
| Efektivita – medián ceny | $0.11 | API zaplacené v tomto běhu; extrakce načtená z cache = 0 $, plná cena memo od nuly je vyšší |
| Ruční hodnocení – spravnost | — | doplňte eval/human_scores.csv |
| Ruční hodnocení – uplnost | — | doplňte eval/human_scores.csv |
| Ruční hodnocení – srozumitelnost | — | doplňte eval/human_scores.csv |
| Ruční hodnocení – pouzitelnost | — | doplňte eval/human_scores.csv |
| Hodnocení modelem (LLM) – spravnost | 3.91 / 5 | n = 11, eval/model_scores.csv; není ruční hodnocení |
| Hodnocení modelem (LLM) – uplnost | 3.73 / 5 | n = 11, eval/model_scores.csv; není ruční hodnocení |
| Hodnocení modelem (LLM) – srozumitelnost | 4.00 / 5 | n = 11, eval/model_scores.csv; není ruční hodnocení |
| Hodnocení modelem (LLM) – pouzitelnost | 3.73 / 5 | n = 11, eval/model_scores.csv; není ruční hodnocení |

Přesnost extrakce se měří jen u závěrek podaných přes daňový portál, kde je ve Sbírce listin i strukturované XML (ground truth: `data/ground_truth/gt.csv`).

## Cena a doba memo od nuly (ruční měření)

Řádky „Efektivita“ výše počítají jen volání API zaplacená v daném běhu. Extrakce výkazů a výroku
auditora se cachuje podle hashe PDF, a když se načte z cache, počítá se za 0 $. Plnou cenu memo od nuly
proto uvádíme z běhu 9. 12. 2026, ve kterém se výkazy vytěžovaly znovu (12 firem, model
`anthropic/claude-sonnet-5.5` přes OpenRouter):

| Ukazatel | Hodnota |
|---|---:|
| Medián ceny na memo (extrakce + výrok auditora + generování) | ≈ 0,23 $ |
| Rozpětí ceny na memo | 0,14–0,67 $ (nejdražší Kofola, rozsáhlá výroční zpráva; po opravě je firma jako IFRS mimo rozsah) |
| Medián doby na memo | ≈ 90 s |
| Celý vzorek (12 firem) | 3,29 $ |
| Opakovaný běh s extrakcí z cache (jen generování memo) | 0,10–0,15 $ na memo, 1,37 $ za vzorek |

Poznámka k přesnosti: u části firem mohla být už v prvním běhu cache výroku auditora nebo některé listiny,
takže čísla berte jako přibližná, nikoli jako přesně změřený náklad.
