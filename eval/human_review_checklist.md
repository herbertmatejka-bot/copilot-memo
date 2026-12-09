# Ruční hodnocení – co u kterého memo ověřit

Vzorek pro ruční hodnocení: 5 memo s různým výsledkem. Memo otevři v aplikaci (záložka Memo) nebo
v `data/demo/{ico}/memo/memo.md`, podklady v záložkách Data a Analýza. Skóre 1–5 podle `rubric.md`
zapisuj do `eval/human_scores.csv`, pak spusť `uv run python eval/run_eval.py`.

Hodnoť nezávisle. Hodnocení modelem (`eval/model_scores.csv`) si přečti až potom, ať tě neovlivní;
ve zprávě pak můžeš obě hodnocení porovnat.

Obecně u každého memo (asi 5 minut):
- 3–4 náhodná čísla z tabulky porovnej s PDF výkazu ve Sbírce listin (odkaz je v kapitole 8).
- Odpovídá doporučení ve shrnutí signálům a DSCR? Nevynechává shrnutí něco podstatného?
- Dalo by se memo poslat dál po drobných úpravách, nebo by se muselo přepsat?

| IČO | Firma | Stupeň | Na co se zaměřit |
|---|---|---|---|
| 45193258 | Liberty Ostrava | E | Hospodářský rok 1. 4.–31. 3.: sedí označení let v tabulce (2022) se Sbírkou listin (závěrka 2021)? Je závěr nedoporučit jasný? |
| 46679120 | STATUS stavební | C | Základní DSCR 8,2x, konzervativní 0,80x pod kovenantem. Je stupeň C (schválit s podmínkami) a jeho vysvětlení přiměřené? |
| 05516269 | Strojírny Prostějov | E | Nulové tržby 2022–2023 a nesoulad rozvahy 2023. Je dobře vysvětleno, proč nejde srovnávat roky? |
| 28646291 | Doprava Veda | A | Pokles marže a porušení kovenantu při EBITDA −20 %. Je stupeň A při DSCR 1,50x obhajitelný? |
| 26381001 | Petr Fiala – velkoobchod | C | Závěrka bez VZZ, DSCR nelze spočítat, proto stupeň zvýšen na C s podmínkou doložit VZZ. Je to rozumné řešení? |
