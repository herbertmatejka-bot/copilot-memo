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
