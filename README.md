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

## Datové zdroje – poznámky

- ARES: `ekonomicke-subjekty/{ico}` (základ) + `ekonomicke-subjekty-vr/{ico}` (statutární orgány).
- Sbírka listin nemá API; odkazy ke stažení jsou vázané na session a vyprší, proto se detail listiny
  před stažením vždy načítá znovu. Max 1 požadavek/s.
- ISIR: `https://isir.justice.cz:8443/isir_cuzk_ws/IsirWsCuzkService`, dotaz `ic`. Při chybě
  služby je výsledek `unknown` a pipeline pokračuje.
