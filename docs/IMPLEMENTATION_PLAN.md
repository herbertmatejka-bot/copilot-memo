# Credit Memo Copilot — implementační plán

Plán pro Claude Code. Fáze odpovídají harmonogramu 8.–15. 12. 2026. Každá fáze má akceptační kritéria;
fáze je hotová, až když všechna platí.

---

## 0. Struktura repozitáře

```
credit-memo-copilot/
├── CLAUDE.md
├── README.md                      # jak spustit, architektura, omezení
├── pyproject.toml
├── .env.example                   # ANTHROPIC_API_KEY=, CMC_MODEL=claude-sonnet-5-5
├── config/
│   └── rules.yaml                 # prahy signálů, scorecard, kovenanty
├── prompts/
│   ├── extract_statements.md
│   ├── extract_audit_notes.md
│   └── memo_<kapitola>.md         # 8 souborů, jeden na kapitolu
├── data/
│   ├── cache/{ico}/               # ares.json, isir.json, sl_index.json, *.pdf, extraction_*.json
│   ├── benchmarks/mpo_nace2.csv   # odvětvové průměry (Herbert doplní ručně)
│   ├── sample/companies.csv       # vzorek 12 firem: ico,name,note
│   └── ground_truth/gt.csv        # ico,year,field,value  (tis. Kč)
├── runs/{ico}/{timestamp}/        # memo.md, memo.docx, metrics.json, run_meta.json
├── src/cmc/
│   ├── __init__.py
│   ├── config.py                  # načtení .env a rules.yaml
│   ├── models.py                  # Pydantic schémata (viz kap. 2)
│   ├── sources/
│   │   ├── ares.py
│   │   ├── sbirka_listin.py
│   │   └── isir.py
│   ├── extraction/
│   │   ├── llm_extract.py
│   │   └── checks.py              # účetní identity
│   ├── analytics/
│   │   ├── metrics.py
│   │   ├── in05.py
│   │   ├── debt_service.py        # anuita, pro forma DSCR, citlivost
│   │   ├── benchmarks.py
│   │   ├── signals.py
│   │   ├── scorecard.py
│   │   └── covenants.py
│   ├── memo/
│   │   ├── generate.py
│   │   ├── validate.py            # validátor čísel a citací
│   │   └── export_docx.py
│   ├── llm.py                     # tenký wrapper nad anthropic SDK
│   ├── pipeline.py                # orchestrace celého běhu
│   └── cli.py
├── app/
│   └── streamlit_app.py
├── eval/
│   ├── run_eval.py
│   └── rubric.md
└── tests/
    ├── fixtures/                  # ruční vzorový výkaz + očekávané ukazatele
    └── test_*.py
```

---

## 1. Fáze 1 (út 8. 12.) — kostra a zdroje dat

### 1.1 Kostra
- `pyproject.toml`, závislosti z CLAUDE.md, `.env.example`, `.gitignore` (`.env`, `data/cache/`, `runs/`).
- `config.py`: načte `.env` a `config/rules.yaml`.
- `llm.py`: funkce `call_structured(prompt, schema, pdf_bytes=None) -> dict` a `call_text(prompt) -> str`.
  - Strukturovaný výstup: forced tool use (`tool_choice={"type": "tool", "name": ...}`) s JSON Schema
    z Pydantic modelu; výsledek validuj Pydanticem, při chybě 1 retry s chybovou hláškou v promptu.
  - PDF posílej jako content block `{"type": "document", "source": {"type": "base64",
    "media_type": "application/pdf", "data": ...}}`. Ověř aktuální tvar v dokumentaci anthropic SDK.
  - Loguj počet tokenů a cenu do `run_meta.json`.

### 1.2 ARES (`sources/ares.py`)
- Základ: `GET https://ares.gov.cz/ekonomicke-subjekty-v-be/rest/ekonomicke-subjekty/{ico}` (bez klíče, JSON).
- Statutáři: endpoint veřejného rejstříku v rámci stejného API (pravděpodobně
  `.../ekonomicke-subjekty-vr/{ico}`). **Ověř** v technické dokumentaci ARES nebo zkusmým voláním.
- Výstup: `CompanyProfile` (viz kap. 2). Validace IČO (8 číslic, kontrolní součet mod 11).
- Cache: `data/cache/{ico}/ares.json`.

### 1.3 Sbírka listin (`sources/sbirka_listin.py`)
Sbírka listin nemá API, je potřeba parsovat HTML na `or.justice.cz`. Postup:
1. Stáhni a ulož několik ukázkových stránek pro 2–3 známá IČO do `tests/fixtures/html/`, prohlédni strukturu.
2. Výchozí nápovědy (**ověřit**): vyhledání subjektu `https://or.justice.cz/ias/ui/rejstrik-$firma?ico={ico}`
   → odkaz se `subjektId`; seznam listin `https://or.justice.cz/ias/ui/vypis-sl-firma?subjektId={id}`;
   detail listiny obsahuje odkazy ke stažení PDF (typicky `/ias/content/download?id=...`).
3. Funkce:
   - `list_documents(ico) -> list[FilingDocument]` (typ listiny, rok/období, datum založení, URL detailu),
   - `pick_financial_statements(docs, years=3)` — vyber účetní závěrky / výroční zprávy za poslední 3 roky,
   - `download(doc) -> Path`.
4. Zdvořilý crawler: 1 požadavek/s, User-Agent s kontaktem, cache, timeout 30 s.
5. Zaznamenej i **datum založení** závěrky (signál „pozdní/chybějící závěrka“).
6. Pokud scraping selže, pipeline pokračuje s PDF nahraným ručně (`--pdf path` v CLI, upload v UI).

### 1.4 ISIR (`sources/isir.py`)
- Cíl: zjistit, zda existuje probíhající nebo ukončené insolvenční řízení pro IČO.
- ISIR má veřejné webové služby (SOAP). Najdi variantu, která umí dotaz podle IČO, a ověř ji.
  Fallback: dotaz přes veřejný vyhledávací formulář `isir.justice.cz`.
- Když nic z toho do 2 hodin nefunguje: vrať `IsirResult(status="unknown")`, memo to uvede
  a signál se vyhodnotí jako „neověřeno“. Neblokuj tím zbytek plánu.

### 1.5 Vzorek
- `data/sample/companies.csv` vyplní Herbert (12 firem). Napiš skript `scripts/prefetch.py`,
  který pro všechny firmy stáhne ARES, ISIR a PDF do cache.

**Akceptace fáze 1:** `prefetch.py` stáhne data pro ≥ 10 z 12 firem; testy validace IČO a parseru
HTML (na uložených fixtures) jsou zelené.

---

## 2. Datová schémata (`models.py`)

```python
class SourceRef(BaseModel):
    kind: Literal["rozvaha", "vzz", "ares", "isir", "mpo", "calc", "input", "text"]
    year: int | None = None
    line: str | None = None          # např. "C.II", "03", "E"
    doc_url: str | None = None
    page: int | None = None

class CompanyProfile(BaseModel):
    ico: str; name: str; legal_form: str; founded: date | None
    address: str; nace: list[str]; statutory: list[str]   # "jméno – funkce"

class Statement(BaseModel):          # jeden rok, hodnoty v tis. Kč, None = neuvedeno
    year: int; period_end: date; unit_original: str; abbreviated: bool
    # Rozvaha – aktiva
    total_assets: float | None            # AKTIVA CELKEM
    fixed_assets: float | None            # B. Stálá aktiva
    current_assets: float | None          # C. Oběžná aktiva
    inventories: float | None             # C.I Zásoby
    receivables: float | None             # C.II Pohledávky (celkem)
    short_term_receivables: float | None  # C.II.2 Krátkodobé pohledávky
    trade_receivables: float | None       # pohledávky z obchodních vztahů (krátkodobé)
    short_term_fin_assets: float | None   # C.III Krátkodobý finanční majetek
    cash: float | None                    # C.IV Peněžní prostředky
    # Rozvaha – pasiva
    total_liabilities_equity: float | None  # PASIVA CELKEM
    equity: float | None                  # A. Vlastní kapitál
    retained_earnings: float | None       # A.IV VH minulých let
    profit_current: float | None          # A.V VH běžného účetního období
    provisions: float | None              # B. Rezervy
    liabilities: float | None             # C. Závazky
    long_term_liabilities: float | None   # C.I Dlouhodobé závazky
    short_term_liabilities: float | None  # C.II Krátkodobé závazky
    bank_loans_long: float | None         # závazky k úvěrovým institucím – dlouhodobé
    bank_loans_short: float | None        # závazky k úvěrovým institucím – krátkodobé
    bonds: float | None                   # vydané dluhopisy
    trade_payables: float | None          # krátkodobé závazky z obchodních vztahů
    # VZZ (druhové členění)
    revenue_products_services: float | None  # I. Tržby z prodeje výrobků a služeb
    revenue_goods: float | None           # II. Tržby za prodej zboží
    cogs_material: float | None           # A. Výkonová spotřeba
    personnel_costs: float | None         # D. Osobní náklady
    depreciation: float | None            # E. Úpravy hodnot v provozní oblasti
    operating_profit: float | None        # * Provozní výsledek hospodaření
    interest_expense: float | None        # J. Nákladové úroky a podobné náklady
    profit_before_tax: float | None       # ** VH před zdaněním
    income_tax: float | None              # L. Daň z příjmů
    net_profit: float | None              # *** VH za účetní období
    total_revenues: float | None          # * Čistý obrat / celkové výnosy (pro IN05)
    sources: dict[str, SourceRef]         # pole -> odkud (strana PDF, řádek)
    extraction_confidence: dict[str, float]

class Metric(BaseModel):
    name: str; value: float | None; unit: Literal["tis. Kč", "%", "x", "dny", "index"]
    year: int; formula: str; inputs: list[SourceRef]
    benchmark: float | None = None; vs_benchmark: Literal["above", "within", "below"] | None = None

class Signal(BaseModel):
    code: str; severity: Literal["high", "medium", "low"]; status: Literal["triggered", "ok", "unknown"]
    evidence: str; sources: list[SourceRef]

class LoanRequest(BaseModel):
    amount: float            # tis. Kč
    purpose: str; years: int; rate_pct: float

class AnalysisResult(BaseModel):
    profile: CompanyProfile; statements: list[Statement]; metrics: list[Metric]
    signals: list[Signal]; in05: float | None; grade: Literal["A","B","C","D","E"]
    score_points: int; covenants: list[str]; sensitivity: dict[str, float | None]
    data_warnings: list[str]
```

---

## 3. Fáze 2 (st 9. 12.) — extrakce výkazů

### 3.1 `extraction/llm_extract.py`
- Vstup: PDF závěrky (může obsahovat rozvahu, VZZ, přílohu, zprávu auditora; může být sken).
- Jedno volání na PDF: prompt `prompts/extract_statements.md` + PDF + JSON Schema `Statement`
  (pro **každý rok** ve výkazu: běžné i minulé období → typicky 2 roky z jednoho PDF).
- Prompt musí požadovat:
  - jednotku výkazu (Kč / tis. Kč / mil. Kč) a převod do tis. Kč dělá **kód**, ne model,
  - u rozvahy sloupec „Netto“ běžného období a „Netto“ minulého období,
  - `null` pro řádek, který ve výkazu není (nehádat),
  - u každého pole číslo strany PDF a označení řádku,
  - příznak `abbreviated`, pokud jde o zkrácený rozsah (často chybí VZZ).
- Pokud jsou ve vzorku velká PDF (> 100 stran), nejdřív najdi strany s výkazy (text obsahuje „ROZVAHA“,
  „VÝKAZ ZISKU A ZTRÁTY“) a pošli jen je; u skenů pošli prvních ~15 stran.

### 3.2 `extraction/checks.py` — účetní identity
- `total_assets ≈ total_liabilities_equity` (tolerance 1 tis. Kč nebo 0,1 %),
- `fixed_assets + current_assets (+ ostatní) ≈ total_assets` (tolerance 1 %, ostatní položky mohou chybět),
- `equity + provisions + liabilities (+ časové rozlišení) ≈ total_liabilities_equity` (tolerance 1 %),
- `profit_current (rozvaha) == net_profit (VZZ)` pro stejný rok.
- Výsledek: `CheckReport(passed: bool, failures: list[str])`. Neúspěch = varování v UI a v memo,
  pipeline pokračuje.

### 3.3 Sloučení let
- Z 2–3 PDF vznikne 3–4 roky dat. Při konfliktu (stejný rok ze dvou PDF) má přednost novější PDF
  (může obsahovat přepočtené srovnávací období) — zaznamenej to do `data_warnings`.

### 3.4 Výhrady auditora (`prompts/extract_audit_notes.md`)
- Samostatné levné volání: najdi ve zprávě auditora nebo příloze výrok (bez výhrad / s výhradou /
  záporný / odmítnutí) a zmínky o nejistotě nepřetržitého trvání (going concern). Vrátit citaci a stranu.

**Akceptace fáze 2:** pro vzorek se uloží `extraction_{year}.json`; identitami projde ≥ 9 z 12 závěrek;
test na fixture (ručně vyplněný JSON) ověří převod jednotek a checks.

---

## 4. Fáze 3 (čt 10. 12.) — analytické jádro

Vše v čistých funkcích bez I/O, pokryto testy na ručně spočítaném příkladu v `tests/fixtures/`.
Každá funkce vrací `Metric` s vyplněnými `inputs`. Dělení nulou nebo chybějící vstup → `value=None`.

### 4.1 `metrics.py`
| Ukazatel | Vzorec |
|---|---|
| Tržby | `revenue_products_services + revenue_goods` |
| Růst tržeb | `tržby_t / tržby_{t-1} − 1` |
| EBITDA | `operating_profit + depreciation` |
| EBITDA marže | `EBITDA / tržby` |
| EBIT | `operating_profit` (zjednodušení, uveď v README) |
| EBIT marže | `EBIT / tržby` |
| ROA | `EBIT / total_assets` |
| ROE | `net_profit / equity` (jen pokud equity > 0) |
| Zadluženost | `(provisions + liabilities) / total_assets` |
| Equity ratio | `equity / total_assets` |
| Finanční dluh | `bank_loans_long + bank_loans_short + bonds` (None → 0 jen pokud výkaz je úplný) |
| Čistý dluh | `finanční dluh − cash − short_term_fin_assets` |
| Čistý dluh / EBITDA | jen pokud EBITDA > 0, jinak signál „záporná EBITDA“ |
| Úrokové krytí | `EBIT / interest_expense` (interest = 0 → `None`, poznámka „bez úroků“) |
| Běžná likvidita | `current_assets / short_term_liabilities` |
| Pohotová likvidita | `(current_assets − inventories) / short_term_liabilities` |
| ČPK | `current_assets − short_term_liabilities` |
| DSO | `trade_receivables / tržby × 365` |
| DIO | `inventories / tržby × 365` |
| DPO | `trade_payables / tržby × 365` (zjednodušení: tržby místo nákladů, uveď v README) |

### 4.2 `in05.py`
```
IN05 = 0.13·(A / CZ) + 0.04·(EBIT / Ú) + 3.97·(EBIT / A) + 0.21·(V / A) + 0.09·(OA / (KZ + KBÚ))
A = total_assets; CZ = provisions + liabilities; Ú = interest_expense (Ú = 0 → člen EBIT/Ú = 9);
EBIT/Ú omezit shora na 9; V = total_revenues; OA = current_assets;
KZ + KBÚ = short_term_liabilities (+ bank_loans_short, pokud není už obsažen v short_term_liabilities)
Zóny: > 1.6 „tvorba hodnoty“, 0.9–1.6 „šedá zóna“, < 0.9 „ohrožení“
```
Ověř si vzorec a prahy proti literatuře (Neumaierová, Neumaier 2005) a uveď zdroj v README.

### 4.3 `debt_service.py`
- Anuita: `P = L · r / (1 − (1 + r)^−n)`, měsíční `r = rate/12`, `n = years·12`, výsledek ročně ×12.
- Pro forma DSCR = `(EBITDA − income_tax) / (interest_expense + roční anuita nového úvěru)`.
  Splátky jistiny stávajících úvěrů z výkazů neznáme → uveď to jako předpoklad v memo
  (konzervativní varianta: přičíst `bank_loans_short` jako splátky do 1 roku, zobrazit obě varianty).
- Citlivost: DSCR při EBITDA −10 %, −20 % a při sazbě +2 p. b.

### 4.4 `benchmarks.py`
- `data/benchmarks/mpo_nace2.csv`: `nace2,year,metric,value`. Vytvoř šablonu s hlavičkou a 1 ukázkovým
  řádkem; data doplní Herbert z publikace MPO „Finanční analýza podnikové sféry“.
- Pro každý `Metric` doplň `benchmark` a `vs_benchmark` (pásmo ±10 % relativně = „within“).
  Chybí-li NACE nebo metrika → `None`, memo napíše „srovnání nedostupné“.

### 4.5 `signals.py` + `config/rules.yaml`
```yaml
signals:
  negative_equity:        {severity: high,   rule: "equity < 0"}
  losses_two_years:       {severity: high,   rule: "net_profit < 0 in last 2 years"}
  revenue_drop:           {severity: medium, threshold: -0.20}
  high_leverage:          {severity: medium, threshold: 4.0}     # čistý dluh / EBITDA
  low_interest_cover:     {severity: medium, threshold: 2.0}
  low_dscr:               {severity: high,   threshold: 1.2}
  low_current_ratio:      {severity: low,    threshold: 1.0}
  negative_ebitda:        {severity: high}
  insolvency:             {severity: high}                        # ISIR, jakékoli řízení za 5 let
  late_or_missing_filing: {severity: medium, months_after_year_end: 12}
  young_company:          {severity: low,    years: 2}
  audit_qualification:    {severity: high}                        # výhrada / going concern
  identity_check_failed:  {severity: low}                         # kvalita dat
scorecard:
  in05_points: {above_1_6: 0, grey: 2, below_0_9: 4, unknown: 2}
  severity_points: {high: 3, medium: 2, low: 1}
  grades: {A: [0, 1], B: [2, 3], C: [4, 5], D: [6, 8], E: [9, 999]}
  force_E_if: [insolvency]
covenants:
  max_net_debt_ebitda: {headroom: 1.0, cap: 4.5}
  min_dscr: 1.2
  reporting: "roční účetní závěrka do 6 měsíců, pololetní výkazy do 3 měsíců"
```
- Signál má stav `triggered` / `ok` / `unknown` (unknown = nelze vyhodnotit, např. chybí VZZ).

### 4.6 `scorecard.py`, `covenants.py`
- Body = body za zónu IN05 + součet bodů za `triggered` signály → stupeň A–E podle `grades`.
- Doporučení: A–B „schválit“, C „schválit s podmínkami“, D–E „nedoporučit“.
- Kovenanty: max čistý dluh/EBITDA = min(aktuální + headroom, cap); min DSCR; reporting.

**Akceptace fáze 3:** `pytest` pokrývá každý ukazatel, IN05, anuitu, DSCR, scorecard na fixture
s ručně spočítanými hodnotami (tolerance 1e-6); `pipeline.analyze(ico)` vrátí `AnalysisResult`
pro ≥ 10 firem vzorku.

---

## 5. Fáze 4 (pá 11. 12.) — generování a validace memo

### 5.1 Kapitoly (`memo/generate.py`, `prompts/memo_*.md`)
| # | Soubor promptu | Vstupní data |
|---|---|---|
| 1 | `memo_summary.md` | grade, doporučení, top 3 signály, klíčové ukazatele (generuj **poslední**) |
| 2 | `memo_profile.md` | CompanyProfile |
| 3 | `memo_loan.md` | LoanRequest, anuita |
| 4 | `memo_financials.md` | metrics (3 roky), benchmarky |
| 5 | `memo_debt_service.md` | DSCR, citlivost, předpoklady |
| 6 | `memo_risks.md` | signals (triggered + unknown), IN05 |
| 7 | `memo_covenants.md` | covenants, grade |
| 8 | `memo_sources.md` | seznam dokumentů, data_warnings — **generuj šablonou v kódu, bez LLM** |

Pravidla promptů (společný blok v každém):
- Piš česky, věcně, ve stylu interního bankovního dokumentu, bez marketingových výrazů.
- Používej **jen** hodnoty z přiloženého JSON. Nic nedopočítávej, nezaokrouhluj jinak, než je uvedeno
  v poli `display` (kód předá každé číslo už naformátované, např. `"12 345 tis. Kč"`, `"1,35x"`, `"8,2 %"`).
- Za každé číslo dej značku zdroje z pole `ref` (např. `[VZZ 2024, ř. E]`).
- Pokud je hodnota `null`, napiš, že údaj není k dispozici, a proč (pole `missing_reason`).
- Délka kapitoly: 80–250 slov; kapitola 4 může mít tabulku v Markdownu (tabulku ale generuje kód,
  LLM píše jen komentář pod ní).

Tabulky ukazatelů skládej v kódu (Markdown), LLM dostane tabulku jako kontext a píše komentář.

### 5.2 Validátor (`memo/validate.py`)
- Najdi všechna čísla v textu (regex pro český formát: mezery jako oddělovač tisíců, desetinná čárka,
  `%`, `x`, `tis. Kč`, `mil. Kč`).
- Povolené hodnoty = všechny `display` hodnoty předané do promptu + roky + čísla kapitol + čísla řádků
  výkazů v citacích.
- Číslo, které není v povolené množině (po normalizaci, tolerance na zaokrouhlení poslední číslice),
  je `UnverifiedNumber`.
- Zkontroluj, že každá věta s číslem má značku zdroje (`[...]`).
- Při nálezu: 1× přegeneruj kapitolu s výpisem chyb v promptu; pokud chyba trvá, číslo obal
  `==číslo==` (zvýraznění) a přidej poznámku do kapitoly 8.
- Ulož report `validation.json` (počty čísel, ověřených, neověřených, vět bez citace) — vstup pro evaluaci.

### 5.3 Export
- `memo.md` → `memo.docx` přes python-docx: nadpisy, tabulky, zvýraznění neověřených čísel žlutě,
  záhlaví „NÁVRH – vygenerováno AI, vyžaduje kontrolu analytika“, datum, verze modelu.
- PDF: volitelně přes LibreOffice (`soffice --headless --convert-to pdf`), pokud je v systému.

**Akceptace fáze 4:** `cli run` vytvoří `memo.md`, `memo.docx`, `validation.json` pro ≥ 3 firmy;
validátor má testy (text s jedním podvrženým číslem → odhalí ho; správný text → 0 nálezů).

---

## 6. Fáze 5 (so 12. 12.) — Streamlit a běh na vzorku

`app/streamlit_app.py`:
1. Sidebar: IČO, výše úvěru (tis. Kč), účel, splatnost (roky), sazba (%), volitelný upload PDF,
   přepínač „použít cache“.
2. Tlačítko „Vytvořit memo“ → průběh po krocích (`st.status`): ARES, Sbírka listin, ISIR, extrakce,
   analýza, generování, validace.
3. Záložka **Data**: extrahované výkazy v `st.data_editor` (analytik může opravit hodnotu) →
   tlačítko „Přepočítat“ znovu spustí analýzu a generování. Výsledek checků identit.
4. Záložka **Analýza**: tabulka ukazatelů se srovnáním s odvětvím, signály (barevně podle závažnosti),
   IN05, stupeň A–E.
5. Záložka **Memo**: vykreslený Markdown, neověřená čísla zvýrazněná, tlačítko stažení DOCX.
6. Záložka **Běh**: doba každého kroku, tokeny, cena, verze promptů a modelu.

Spusť pipeline na všech 12 firmách (`scripts/run_sample.py`), zapiš kategorie selhání do
`runs/sample_report.md`.

**Akceptace fáze 5:** pipeline doběhne do konce u ≥ 10 z 12 firem; UI funguje z cache bez internetu
(kromě volání LLM).

---

## 7. Fáze 6 (ne 13. 12.) — evaluace

`eval/run_eval.py` vytvoří `eval/results.md` a `eval/results.csv`:
| Metrika | Výpočet |
|---|---|
| Přesnost extrakce | shoda s `gt.csv` po polích (|rozdíl| ≤ 1 tis. Kč), zvlášť textová PDF a skeny |
| Pass rate identit | podíl závěrek s `CheckReport.passed` |
| Věrnost čísel | ověřená čísla / všechna čísla v memo (z `validation.json`) |
| Pokrytí citacemi | věty s číslem a citací / věty s číslem |
| Robustnost | firmy s doběhnutou pipeline / 12, kategorie selhání |
| Efektivita | medián doby běhu a ceny API na memo |

`eval/rubric.md`: hodnoticí formulář 1–5 pro správnost, úplnost, srozumitelnost, použitelnost +
pole pro komentář. Výsledky ručního hodnocení se vyplní do `eval/human_scores.csv` a skript je zahrne.

**Akceptace fáze 6:** `results.md` obsahuje všechny metriky a je připravená ke vložení do zprávy.

---

## 8. Mimo rozsah (nedělat)
Přihlašování uživatelů, databázový server, cloud deploy, ML model pravděpodobnosti defaultu,
IFRS a konsolidované závěrky, fyzické osoby, ocenění zajištění, napojení na bankovní systémy.

## 9. Známá rizika a fallbacky
- justice.cz změní HTML / blokuje → ruční upload PDF + cache vzorku.
- ISIR WS nefunguje → `status="unknown"`, pokračovat.
- Extrakce skenů je nepřesná → zúžit vzorek na textová PDF, skeny popsat jako omezení.
- Rate limit API → sekvenční běh, cache výsledků extrakce (extrakce se pro stejné PDF nikdy neopakuje).
