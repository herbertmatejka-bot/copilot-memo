# Hodnoticí formulář – credit memo (ruční hodnocení)

Hodnotitel přečte memo (`runs/{ico}/{čas}/memo.docx`) a porovná ho s podklady (výkazy ve Sbírce listin,
záložky Data a Analýza v aplikaci). Každé kritérium hodnoťte 1–5 (5 = nejlepší). Výsledek zapište
do `eval/human_scores.csv` (jeden řádek na memo).

| Kritérium | 1 | 3 | 5 |
|---|---|---|---|
| **Správnost** (`spravnost`) | více věcných chyb nebo čísel bez opory v datech | ojedinělé nepřesnosti, které nemění závěr | všechna tvrzení a čísla odpovídají podkladům |
| **Úplnost** (`uplnost`) | chybí podstatné části (zadlužení, dluhová služba, rizika) | pokrývá hlavní oblasti, některá rizika chybí | pokrývá vše podstatné včetně chybějících dat a předpokladů |
| **Srozumitelnost** (`srozumitelnost`) | nepřehledné, opakující se, nejasné závěry | čitelné, místy rozvláčné | stručné, logicky členěné, jasný závěr |
| **Použitelnost** (`pouzitelnost`) | analytik by memo musel napsat znovu | použitelné po větších úpravách | použitelné po drobných úpravách |

Pole `komentar`: konkrétní chyby, chybějící informace, návrhy na zlepšení.
