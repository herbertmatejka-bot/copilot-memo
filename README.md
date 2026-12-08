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
- **Aplikace** (náhled): `uv run streamlit run app/streamlit_app.py` – záložky Data a Analýza.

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
- **Benchmarky** MPO („Finanční analýza podnikové sféry“) se doplňují do `data/benchmarks/mpo_nace2.csv`.

## Datové zdroje – poznámky

- ARES: `ekonomicke-subjekty/{ico}` (základ), `ekonomicke-subjekty-vr/{ico}` (statutární orgány),
  `ekonomicke-subjekty-res/{ico}` (převažující NACE pro benchmarky).
- Sbírka listin nemá API; odkazy ke stažení jsou vázané na session a vyprší, proto se detail listiny
  před stažením vždy načítá znovu. Max 1 požadavek/s.
- ISIR: `https://isir.justice.cz:8443/isir_cuzk_ws/IsirWsCuzkService`, dotaz `ic`. Při chybě
  služby je výsledek `unknown` a pipeline pokračuje.
