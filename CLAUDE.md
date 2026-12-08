# Credit Memo Copilot — instrukce pro Claude Code

Školní projekt (VŠE, Fintech, předmět Data a analytika). Termín odevzdání: **15. 12. 2026**.
Autor: Herbert. Kompletní plán je v `docs/IMPLEMENTATION_PLAN.md`. Před každou fází si ho přečti.

## Co stavíme

Asistenta pro úvěrového analytika. Vstupem je IČO české firmy a parametry požadovaného úvěru.
Výstupem je návrh credit memo v češtině (Markdown, DOCX) s finanční analýzou, rizikovými signály,
stupněm rizika A–E a odkazem na zdroj u každého čísla.

Pipeline: `ARES + Sbírka listin + ISIR` → `extrakce výkazů (LLM)` → `analytika (Python)` →
`generování kapitol (LLM)` → `validace čísel (Python)` → `Streamlit + export DOCX`.

## Nepřekročitelná pravidla

1. **Čísla počítá kód, nikdy LLM.** LLM smí (a) extrahovat řádky výkazů z PDF do JSON schématu
   a (b) psát text z hotových, předem spočítaných hodnot. Žádný ukazatel nesmí vzniknout v promptu.
2. **Každé číslo v memo musí mít zdroj** ve tvaru `[VZZ 2024, ř. 03]`, `[Rozvaha 2024, ř. C.II]`,
   `[ARES]`, `[ISIR]`, `[Výpočet: DSCR]`, `[MPO, NACE 25]`, `[Vstup analytika]`.
3. **Validátor čísel je povinný krok.** Číslo v textu, které neodpovídá žádné spočítané nebo extrahované
   hodnotě, se nesmí dostat do výstupu bez zvýraznění.
4. **Chybějící data se nehalucinují.** Pokud ukazatel nejde spočítat (např. zkrácená závěrka bez VZZ),
   je `None` a memo to výslovně uvede.
5. **Rozsah drž.** Nepřidávej funkce mimo plán (žádné přihlašování, databáze uživatelů, deploy do cloudu,
   ML model na default). Když něco v plánu nejde, zastav se a napiš proč a jaké jsou možnosti.
   *Výjimka schválená Herbertem 8. 12. 2026:* veřejné **read-only demo** na Renderu (`render.yaml`,
   `CMC_DEMO=1`). Zobrazuje jen uložené snímky z `data/demo/` (`scripts/build_demo.py`), nevolá AI ani
   rejstříky a na serveru není API klíč. Plnohodnotný běh zůstává lokální.
6. **Demo nesmí záviset na justice.cz.** Vždy musí fungovat ruční nahrání PDF a běh z cache.

## Technologie

- Python 3.12, `uv` (nebo `pip` + `requirements.txt`), Pydantic v2, httpx, BeautifulSoup4, pandas,
  anthropic SDK, Streamlit, python-docx, pytest, python-dotenv, PyYAML.
- Model: `claude-sonnet-5-5`, nastavitelný přes `CMC_MODEL` v `.env`. Poskytovatel přes `CMC_PROVIDER`:
  `openrouter` (výchozí v `.env`, klíč `OPENROUTER_API_KEY`, model `anthropic/claude-sonnet-5.5`, anthropic SDK
  s `base_url=https://openrouter.ai/api`) nebo `anthropic` (klíč `ANTHROPIC_API_KEY`).
- `.env` nikdy necommituj; drž `.env.example`.

## Konvence

- Kód, identifikátory a komentáře anglicky. Texty v UI a memo česky.
- Peněžní částky interně v **tis. Kč** (float). Jednotku extrahovaného výkazu vždy převeď.
- Každý ukazatel je objekt `Metric(name, value, formula, inputs: list[SourceRef], year)`.
- Prompty jsou v `prompts/*.md`, verzované v gitu. Každý běh ukládá použité verze promptů a modelu.
- Konfigurace prahů a scorecardu v `config/rules.yaml`, ne natvrdo v kódu.
- Síťové volání vždy s timeoutem, retry (max 3) a cache na disku. K justice.cz max 1 požadavek/s.

## Jak pracovat

- Postupuj po fázích z plánu. Na konci fáze: testy zelené, krátké shrnutí, commit `phase N: ...`.
- U každé fáze napiš nejdřív testy pro deterministické části (ukazatele, IN05, anuita, validátor).
- Struktura HTML na or.justice.cz a odpovědi API se mohou lišit od nápověd v plánu. **Nejdřív si je
  stáhni a prohlédni**, teprve pak piš parser. Nápovědy v plánu ber jako výchozí bod, ne jako fakt.
- Když narazíš na rozhodnutí, které mění rozsah nebo harmonogram, zeptej se Herberta.

## Příkazy

```bash
uv sync                                   # instalace
uv run pytest -q                          # testy
uv run python -m cmc.cli run --ico 12345678 --amount 5000 --purpose "provozní úvěr" --years 5 --rate 6.5
uv run streamlit run app/streamlit_app.py # UI
uv run python eval/run_eval.py            # evaluace na vzorku
uv run python scripts/build_demo.py       # snímky pro veřejné demo (data/demo/)
```
