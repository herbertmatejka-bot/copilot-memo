# Credit Memo Copilot

Asistent pro úvěrového analytika (školní projekt VŠE, Fintech – Data a analytika).
Vstup: IČO české firmy a parametry úvěru. Výstup: návrh credit memo v češtině se zdrojem u každého čísla.

Plán: [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md), pravidla pro vývoj: [`CLAUDE.md`](CLAUDE.md).

## Instalace

```bash
uv sync
cp .env.example .env   # doplnit ANTHROPIC_API_KEY
uv run pytest -q
```

## Stav

- **Fáze 1 – zdroje dat** (hotovo): ARES (profil, statutáři), ISIR (SOAP `IsirWsCuzkService`),
  Sbírka listin (seznam listin, výběr závěrek za 3 roky, stažení PDF/XML), cache v `data/cache/{ico}/`.

```bash
uv run python -m cmc.cli fetch --ico 05516269                          # jedna firma
uv run python scripts/prefetch.py --csv data/sample/companies.csv      # celý vzorek
```

- **Fáze 2 – extrakce výkazů** (LLM přes OpenRouter/Anthropic): převod jednotek a mapování stran
  dělá kód, výsledky v cache podle hashe PDF; kontrola účetních identit; u závěrek podaných přes
  daňový portál se přesnost měří proti XML (`scripts/extract_sample.py`).
- **Fáze 3 – analytika**: ukazatele, IN05, anuita a pro forma DSCR s citlivostí, oborové benchmarky,
  rizikové signály a scorecard podle `config/rules.yaml`, kovenanty.
- **Fáze 4 – memo**: kapitoly generuje LLM z předem spočítaných hodnot, validátor čísel ověřuje
  každé číslo proti extrahovaným a spočítaným hodnotám, export Markdown + DOCX
  (`uv run python -m cmc.cli run --ico ...`).
- **Fáze 5 – aplikace a vzorek**: `uv run streamlit run app/streamlit_app.py` – záložky Data, Analýza,
  Memo, Běh; běh na vzorku `uv run python scripts/run_sample.py` → `runs/sample_report.md`.
- **Fáze 6 – evaluace**: `uv run python eval/run_eval.py` → `eval/results.md`, `eval/results.csv`;
  ruční hodnocení podle `eval/rubric.md` se doplňuje do `eval/human_scores.csv`.

## Metodika a zjednodušení

- **EBIT** = provozní výsledek hospodaření (VZZ řádek „*“), bez finančních položek.
- **DPO** = závazky z obchodních vztahů / tržby × 365 (správně by se dělilo náklady; zjednodušení).
- **Procentní ukazatele** se ukládají v procentních bodech (8,2 = 8,2 %).
- **IN05** = 0,13·A/CZ + 0,04·EBIT/NÚ + 3,97·EBIT/A + 0,21·V/A + 0,09·OA/(KZ+KBÚ); EBIT/NÚ omezeno na 9
  (při nulových úrocích 9), V = čistý obrat (není-li vykázán, tržby), KZ+KBÚ = krátkodobé závazky
  (od 2016 obsahují i krátkodobé bankovní úvěry). Zóny: > 1,6 tvorba hodnoty, 0,9–1,6 šedá zóna,
  < 0,9 ohrožení. Zdroj: Neumaierová, I., Neumaier, I. (2005). Index IN05. In: *Evropské finanční
  systémy*. Brno: Masarykova univerzita, s. 143–148.
- **DSCR** pro forma = (EBITDA − daň) / (nákladové úroky + roční anuita nového úvěru). Splátky jistiny
  stávajících úvěrů z výkazů neznáme; konzervativní varianta přičítá krátkodobé bankovní úvěry.
- **Scorecard** (`config/rules.yaml`): body za IN05 a spuštěné signály → stupeň A–E. Konzervativní DSCR
  (včetně krátkodobých bankovních úvěrů) pod 1,2x je samostatný signál střední závažnosti. Když DSCR nejde
  spočítat (např. závěrka bez VZZ), stupeň je nejlépe C (`min_grade_if_unknown`) a přibude podmínka čerpání
  doložit VZZ. Výkazy podle IFRS se nepřebírají (mimo rozsah, stejně jako ESEF).
- **Benchmarky** MPO („Finanční analýza podnikové sféry“) se doplňují do `data/benchmarks/mpo_nace2.csv`.

## Veřejné demo (Render)

Read-only verze pro sdílení odkazem: `CMC_DEMO=1`. Aplikace nabízí jen firmy ze vzorku a načítá jejich
uložené snímky z `data/demo/{ico}/` (profil, ISIR, listiny, vytěžené výkazy, kontroly, výrok auditora
a poslední vygenerované memo). Ukazatele, IN05, DSCR a scorecard se počítají živě v Pythonu, takže
parametry úvěru i ruční opravy fungují. Volání AI i síťové požadavky jsou v demo režimu zablokované
přímo v `llm.client()` a `http.request()`. Na serveru proto není potřeba žádný klíč a nic se neplatí.

Postup:
1. Lokálně (s klíčem) vytěžit a vygenerovat memo: `uv run python scripts/run_sample.py`.
2. Uložit snímky: `uv run python scripts/build_demo.py` (sám běží v demo režimu a nic neplatí). Výsledek je
   v `data/demo/` (~1–2 MB) a commituje se do gitu; `data/cache/` (stovky MB PDF) ne.
3. Push na GitHub a na Renderu *New → Blueprint* s tímto repozitářem. `render.yaml` nastaví build
   (`uv sync`), start (`streamlit run`) a `CMC_DEMO=1`. Stačí free plán; po 15 min nečinnosti usne
   a první načtení pak trvá zhruba minutu.

Lokální vyzkoušení dema: `CMC_DEMO=1 uv run streamlit run app/streamlit_app.py`.

## Datové zdroje – poznámky

- ARES: `ekonomicke-subjekty/{ico}` (základ), `ekonomicke-subjekty-vr/{ico}` (statutární orgány),
  `ekonomicke-subjekty-res/{ico}` (převažující NACE pro benchmarky).
- Sbírka listin nemá API; odkazy ke stažení jsou vázané na session a vyprší, proto se detail listiny
  před stažením vždy načítá znovu. Max 1 požadavek/s.
- ISIR: `https://isir.justice.cz:8443/isir_cuzk_ws/IsirWsCuzkService`, dotaz `ic`. Při chybě
  služby je výsledek `unknown` a pipeline pokračuje.
