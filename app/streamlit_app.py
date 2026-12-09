"""Credit Memo Copilot – Streamlit UI (phase 5 preview: Data tab).

Run: uv run streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import csv
import re
from datetime import date

import pandas as pd
import streamlit as st

from cmc import config, demo, llm, pipeline, run_history
from cmc.analytics import in05 as in05_mod, metrics as metrics_mod, scorecard, signals as signals_mod
from cmc.extraction.fields import FIELDS
from cmc.models import LoanRequest

st.set_page_config(page_title="Credit Memo Copilot", page_icon="📄", layout="wide")


# --- formatting helpers ----------------------------------------------------------------------


def fmt_num(x: float | None, decimals: int = 0) -> str:
    if x is None:
        return "—"
    s = f"{x:,.{decimals}f}".replace(",", " ").replace(".", ",")
    return s.replace("-", "−")


def fmt_date(d: date | None) -> str:
    return f"{d.day}. {d.month}. {d.year}" if d else "—"


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def sample_companies() -> list[dict]:
    path = config.ROOT / "data" / "sample" / "companies.csv"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("ico", "").strip()]


# --- sidebar: inputs -------------------------------------------------------------------------

st.sidebar.title("Credit Memo Copilot")
st.sidebar.caption("Návrh úvěrového memo z veřejných rejstříků. Výstup je NÁVRH pro analytika.")

DEMO = config.demo_mode()

if DEMO:
    snapshots = demo.available()
    st.sidebar.info("**Demo režim** – zobrazují se uložené výsledky firem ze vzorku. "
                    "AI ani rejstříky se nevolají, nic se neplatí.")
    if not snapshots:
        st.error("V `data/demo/` nejsou žádné uložené snímky – spusťte `scripts/build_demo.py`.")
        st.stop()
    demo_labels = [f"{s['name']} ({s['ico']})" + (" · memo" if s["has_memo"] else "") for s in snapshots]
else:
    samples = sample_companies()
    labels = ["— vlastní IČO —"] + [f"{r['name']} ({r['ico']})" for r in samples]
    choice = st.sidebar.selectbox("Firma ze vzorku", labels)
    default_ico = "" if choice == labels[0] else samples[labels.index(choice) - 1]["ico"]

with st.sidebar.form("inputs"):
    if DEMO:
        ico = snapshots[st.selectbox("Firma", range(len(snapshots)), format_func=lambda i: demo_labels[i])]["ico"]
    else:
        ico = st.text_input("IČO", value=default_ico, max_chars=10, placeholder="např. 05516269")
    st.markdown("**Požadovaný úvěr**")
    amount = st.number_input("Částka (tis. Kč)", min_value=0.0, value=5000.0, step=500.0)
    purpose = st.text_input("Účel", value="provozní úvěr")
    c1, c2 = st.columns(2)
    years_loan = c1.number_input("Splatnost (roky)", min_value=1, max_value=30, value=5)
    rate = c2.number_input("Sazba (% p. a.)", min_value=0.0, max_value=30.0, value=6.5, step=0.25)
    if not DEMO:
        st.markdown("**Zdroje**")
        use_registry = st.checkbox("Stáhnout závěrky ze Sbírky listin", value=True)
        n_years = st.slider("Počet let závěrek", 1, 5, 3)
        uploads = st.file_uploader("Nebo nahrát závěrky (PDF)", type=["pdf"], accept_multiple_files=True)
        extract = st.checkbox("Vytěžit výkazy pomocí AI (placené volání)", value=True,
                              help="Již vytěžená PDF se berou z cache a nic nestojí.")
        use_cache = st.checkbox("Použít cache rejstříků", value=True,
                                help="Vypnuto = znovu stáhnout ARES, ISIR a seznam listin.")
        make_memo = st.checkbox("Rovnou vygenerovat memo (AI)", value=False)
    submitted = st.form_submit_button("Vytvořit analýzu", type="primary", width="stretch")

if not DEMO:
    st.sidebar.caption(f"Model: `{config.model_name()}` · poskytovatel: `{config.provider()}`")


class StepTimer:
    """Progress callback that also measures how long each step took."""

    def __init__(self, status):
        self.status, self.steps, self._t, self._name = status, [], None, None

    def __call__(self, message: str) -> None:
        import time
        now = time.monotonic()
        if self._name is not None:
            self.steps.append({"Krok": self._name, "Doba (s)": round(now - self._t, 1)})
        self._name, self._t = message, now
        self.status.write(message)

    def finish(self) -> list[dict]:
        self("Hotovo")
        return [s for s in self.steps if s["Krok"] != "Hotovo"]


if submitted and DEMO:
    llm.reset_usage()
    loan_req = LoanRequest(amount=amount, purpose=purpose, years=int(years_loan), rate_pct=rate)
    result = demo.load_snapshot(ico)
    st.session_state["result"] = result
    st.session_state["analysis"] = pipeline.analyze(result, loan_req) if result else None
    st.session_state["memo"] = demo.load_memo(ico)
    st.session_state["usage"] = llm.usage.summary()
    st.session_state["loan"] = loan_req
    st.session_state["timings"] = None
elif submitted:
    llm.reset_usage()
    loan_req = LoanRequest(amount=amount, purpose=purpose, years=int(years_loan), rate_pct=rate)
    st.session_state.pop("memo", None)
    with st.status("Zpracovávám…", expanded=True) as status:
        timer = StepTimer(status)
        result = pipeline.gather(
            ico, years=n_years, uploads=[(u.name, u.getvalue()) for u in uploads or []],
            use_registry=use_registry, extract=extract, refresh=not use_cache, progress=timer,
        )
        timer("Analýza a scorecard")
        analysis = pipeline.analyze(result, loan_req)
        if make_memo and analysis is not None:
            from cmc.memo import generate as memo_gen
            try:
                st.session_state["memo"] = memo_gen.generate(analysis, result, loan_req, progress=timer)
            except Exception as exc:
                st.error(f"Generování memo selhalo: {type(exc).__name__}: {exc}")
        st.session_state["timings"] = timer.finish()
        if st.session_state.get("memo") is None:
            run_history.record(result.ico, llm.usage.summary()["calls"], {"note": "běh bez memo"})
        status.update(label="Hotovo" if not result.errors else "Dokončeno s chybami",
                      state="complete" if not result.errors else "error", expanded=False)
    st.session_state["result"] = result
    st.session_state["analysis"] = analysis
    st.session_state["usage"] = llm.usage.summary()
    st.session_state["loan"] = loan_req

result: pipeline.DataResult | None = st.session_state.get("result")

st.markdown(":orange[**NÁVRH – vygenerováno AI, vyžaduje kontrolu analytika**]"
            + (" · :blue[demo: uložené výsledky, bez volání AI]" if DEMO else ""))
if result is None:
    st.title("Credit Memo Copilot")
    if DEMO:
        st.info("Vyberte vlevo firmu ze vzorku a klikněte na **Vytvořit analýzu**. Data, vytěžené výkazy "
                "a memo jsou předem připravené; ukazatele a DSCR se počítají živě podle zadaného úvěru.")
    else:
        st.info("Zadejte IČO vlevo (nebo vyberte firmu ze vzorku) a klikněte na **Vytvořit analýzu**.")
    st.stop()

for e in result.errors:
    st.error(e)

tab_data, tab_analysis, tab_memo, tab_run = st.tabs(["Data", "Analýza", "Memo", "Běh"])

# --- Data tab --------------------------------------------------------------------------------

with tab_data:
    p = result.profile
    if p:
        st.header(p.name)
        c = st.columns(4)
        c[0].metric("IČO", p.ico)
        c[1].metric("Právní forma", p.legal_form)
        c[2].metric("Založena", fmt_date(p.founded))
        if p.founded:
            c[3].metric("Stáří firmy", f"{months_between(p.founded, date.today()) // 12} let")
        st.caption(f"📍 {p.address} · stav v OR: {p.status or 'neuvedeno'} · zdroj [ARES]")
        col_a, col_b = st.columns(2)
        with col_a:
            st.subheader("Statutární orgán")
            if p.statutory:
                st.markdown("\n".join(f"- {s}" for s in p.statutory))
            else:
                st.write("Neuvedeno v ARES.")
            st.caption("NACE: " + (", ".join(p.nace[:12]) or "—"))
        with col_b:
            st.subheader("Insolvenční rejstřík")
            r = result.isir
            if r is None:
                st.write("—")
            elif r.status == "none":
                st.success("Žádné insolvenční řízení [ISIR]")
            elif r.status == "found":
                st.error(f"Nalezeno řízení: {len(r.proceedings)} [ISIR]")
                for pr in r.proceedings:
                    st.markdown(f"- **{pr.file_number}** – {pr.status or 'stav neuveden'}, "
                                f"zahájeno {fmt_date(pr.started)}"
                                + (f", ukončeno {fmt_date(pr.ended)}" if pr.ended else "")
                                + (f" ([detail]({pr.url}))" if pr.url else ""))
            else:
                st.warning(f"Neověřeno – {r.note}")

    # filings
    st.subheader("Účetní závěrky ve Sbírce listin")
    fin = [d for d in result.all_documents if d.is_financial and d.years]
    if fin:
        picked = {dr.doc.number for dr in result.docs}
        rows = []
        for d in sorted(fin, key=lambda d: (max(d.years), d.filed_on or date.min), reverse=True)[:12]:
            arrived = d.received_on or d.filed_on
            delay = months_between(date(max(d.years), 12, 31), arrived) if arrived else None
            rows.append({"Použito": "✅" if d.number in picked else "", "Rok": max(d.years),
                         "Typ listiny": d.doc_type, "Došlo na soud": fmt_date(d.received_on),
                         "Založeno": fmt_date(d.filed_on),
                         "Měsíců po konci roku": delay, "Značka": d.number})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    elif result.profile:
        st.write("Ze Sbírky listin nebylo nic načteno.")

    # processed documents
    if result.docs:
        st.subheader("Zpracované dokumenty")
        for dr in result.docs:
            ext = dr.extraction
            if ext:
                o = ext.output
                st.markdown(
                    f"✅ **{dr.doc.number}** – `{ext.pdf}`, odesláno {len(ext.pages_sent)} str., "
                    f"jednotka {o.unit}, {'IFRS' if o.framework == 'ifrs' else 'české účetnictví' if o.framework == 'cz_gaap' else 'rámec neurčen'}"
                    f"{', konsolidované' if o.consolidated else ''}, roky {', '.join(str(y.year) for y in o.years) or '—'}")
            else:
                st.markdown(f"⚠️ **{dr.doc.number}** – {dr.error or 'nezpracováno (extrakce vypnuta)'}")

    # statements
    st.subheader("Vytěžené výkazy (tis. Kč)")
    stmts = result.statements
    if not stmts:
        st.info("Žádné vytěžené výkazy. Zapněte extrakci nebo nahrajte PDF závěrky.")
    else:
        years = [s.year for s in stmts]
        st.caption("Hodnoty lze opravit přímo v tabulce (dvojklik na buňku) a pak kliknout na **Přepočítat**. "
                   "Opravená hodnota se v memu cituje jako [Vstup analytika].")
        rows = []
        for f in FIELDS:
            row = {"pole": f.name, "Výkaz": "Rozvaha" if f.kind == "rozvaha" else "VZZ", "Položka": f.label}
            for s in stmts:
                row[str(s.year)] = getattr(s, f.name)
            rows.append(row)
        original = pd.DataFrame(rows)
        edited = st.data_editor(
            original, hide_index=True, width="stretch", height=36 * (len(rows) + 1),
            disabled=["pole", "Výkaz", "Položka"], key=f"editor_{result.ico}",
            column_config={"pole": None, **{str(y): st.column_config.NumberColumn(str(y), format="localized")
                                            for y in years}},
        )
        st.markdown("**Účetní identity:** " + " · ".join(
            f"{c_.year} {'✅' if c_.passed else '❌'}" for c_ in result.checks))
        if st.button("Přepočítat s opravenými hodnotami"):
            edits = {}
            for i, f in enumerate(FIELDS):
                for y in years:
                    old, new = original.at[i, str(y)], edited.at[i, str(y)]
                    old = None if pd.isna(old) else float(old)
                    new = None if pd.isna(new) else float(new)
                    if old != new:
                        edits[(y, f.name)] = new
            if edits:
                corrected = pipeline.apply_corrections(result, edits)
                st.session_state["result"] = corrected
                st.session_state["analysis"] = pipeline.analyze(corrected, st.session_state["loan"])
                st.session_state.pop("memo", None)
                st.rerun()
            else:
                st.info("Žádná hodnota nebyla změněna.")
        abbreviated = [str(s.year) for s in stmts if s.abbreviated]
        if abbreviated:
            st.warning("Zkrácený rozsah nebo chybí VZZ za roky: " + ", ".join(abbreviated)
                       + ". Ukazatele z VZZ nebude možné spočítat.")
        for c_ in result.checks:
            for fail in c_.failures:
                st.error(f"{c_.year}: {fail}")

        with st.expander("Zdroj každé hodnoty (listina, strana, řádek)"):
            year = st.selectbox("Rok", years)
            s = next(x for x in stmts if x.year == year)
            src_rows = []
            for f in FIELDS:
                v = getattr(s, f.name)
                if v is None:
                    continue
                ref = s.sources.get(f.name)
                tag = f"[{'Rozvaha' if f.kind == 'rozvaha' else 'VZZ'} {year}, ř. {ref.line if ref else f.line}]"
                src_rows.append({"Položka": f.label, "Hodnota": fmt_num(v), "Zdroj": tag,
                                 "Strana PDF": ref.page if ref and ref.page else None,
                                 "Listina": ref.doc_url if ref else None})
            st.dataframe(pd.DataFrame(src_rows), hide_index=True, width="stretch",
                         column_config={"Listina": st.column_config.LinkColumn("Listina")})

        # accuracy against XML when available
        pairs = [(dr.doc.number, s, dr.ground_truth[s.year]) for dr in result.docs if dr.extraction
                 for s in dr.extraction.statements if s.year in dr.ground_truth]
        if pairs:
            ok = total = 0
            for _, s, g in pairs:
                for f in FIELDS:
                    gv, v = getattr(g, f.name), getattr(s, f.name)
                    if gv is None or (v is None and abs(gv) < 0.5):
                        continue
                    total += 1
                    ok += v is not None and abs(v - gv) <= max(1.0, 0.005 * abs(gv))
            st.caption(f"Kontrola proti strukturovanému XML z daňového portálu: shoda {ok}/{total} polí "
                       f"({ok / max(total, 1):.0%}).")

    if result.warnings:
        with st.expander(f"Varování ({len(result.warnings)})", expanded=False):
            for w in result.warnings:
                st.markdown(f"- {w}")

def fmt_metric(value: float | None, unit: str) -> str:
    if value is None:
        return "—"
    if unit == "%":
        return fmt_num(value, 1) + " %"
    if unit == "x":
        return fmt_num(value, 2) + "x"
    if unit == "dny":
        return fmt_num(value, 0) + " dní"
    if unit == "index":
        return fmt_num(value, 2)
    return fmt_num(value, 0)


STATUS_ICON = {"triggered": "🔴 spuštěn", "ok": "🟢 v pořádku", "unknown": "⚪ neověřeno"}
SEVERITY = {"high": "vysoká", "medium": "střední", "low": "nízká"}
GRADE_COLOR = {"A": "green", "B": "green", "C": "orange", "D": "red", "E": "red"}

with tab_analysis:
    a = st.session_state.get("analysis")
    loan: LoanRequest | None = st.session_state.get("loan")
    if a is None:
        st.info("Analýzu nelze provést – nejsou k dispozici vytěžené výkazy. "
                "Zkontrolujte záložku Data (extrakce, ruční nahrání PDF).")
    else:
        last_year = a.statements[0].year
        rec = scorecard.RECOMMENDATION[a.grade]
        c = st.columns(4)
        c[0].markdown(f"### Stupeň rizika: :{GRADE_COLOR[a.grade]}[{a.grade}]")
        c[0].caption(f"{a.score_points} bodů · doporučení: **{rec}**")
        z = in05_mod.zone(a.in05)
        c[1].metric(f"IN05 ({last_year})", fmt_metric(a.in05, "index"),
                    help="Neumaierová, Neumaier (2005). Zóny: > 1,6 tvorba hodnoty, 0,9–1,6 šedá zóna, < 0,9 ohrožení.")
        c[1].caption(in05_mod.ZONE_LABELS.get(z, "nelze spočítat"))
        c[2].metric("Pro forma DSCR", fmt_metric(a.sensitivity.get("dscr_base"), "x"))
        c[2].caption("konzervativně " + fmt_metric(a.sensitivity.get("dscr_conservative"), "x"))
        ann = metrics_mod.get(a.metrics, "annuity_annual")
        c[3].metric("Roční splátka nového úvěru", fmt_metric(ann.value if ann else None, "tis. Kč") + " tis. Kč")
        if loan:
            c[3].caption(f"{fmt_num(loan.amount)} tis. Kč, {loan.years} let, {fmt_num(loan.rate_pct, 2)} % p. a.")

        _, _, breakdown = scorecard.score(a.in05, a.signals)
        st.caption("Body: " + ", ".join(
            f"{'IN05' if k == 'in05' else signals_mod.LABELS.get(k, k)} {v}" for k, v in breakdown.items()))

        st.subheader("Rizikové signály")
        order = {"triggered": 0, "unknown": 1, "ok": 2}
        rows = [{"Stav": STATUS_ICON[s_.status], "Signál": signals_mod.LABELS.get(s_.code, s_.code),
                 "Závažnost": SEVERITY[s_.severity], "Zdůvodnění": s_.evidence}
                for s_ in sorted(a.signals, key=lambda x: (order[x.status], x.severity != "high"))]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

        st.subheader("Finanční ukazatele")
        years = [s_.year for s_ in a.statements]
        names = list(metrics_mod.LABELS) + ["in05"]
        rows = []
        for n in names:
            row = {"Ukazatel": metrics_mod.LABELS.get(n, "IN05")}
            unit = "index"
            for y in years:
                m = metrics_mod.get(a.metrics, n, y)
                unit = m.unit if m else unit
                row[str(y)] = fmt_metric(m.value if m else None, unit)
            m_last = metrics_mod.get(a.metrics, n, last_year)
            row["Obor (MPO)"] = fmt_metric(m_last.benchmark, unit) if m_last and m_last.benchmark is not None else "—"
            row["Vzorec"] = m_last.formula if m_last else ""
            rows.append(row)
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=38 * (len(rows) + 1))
        if all(m.benchmark is None for m in a.metrics):
            st.caption("Oborové srovnání: data MPO zatím nejsou doplněna v `data/benchmarks/mpo_nace2.csv`.")

        st.subheader("Dluhová služba a citlivost")
        sens_labels = {"dscr_base": "Základní scénář", "dscr_conservative": "Konzervativní (+ krátkodobé úvěry)",
                       "dscr_ebitda_minus_10": "EBITDA −10 %", "dscr_ebitda_minus_20": "EBITDA −20 %",
                       "dscr_rate_plus_2": "Sazba +2 p. b."}
        st.dataframe(pd.DataFrame([{"Scénář": sens_labels[k], "DSCR": fmt_metric(v, "x"),
                                    "Splňuje 1,2x": "—" if v is None else ("✅" if v >= 1.2 else "❌")}
                                   for k, v in a.sensitivity.items()]), hide_index=True, width="stretch")
        st.caption("Předpoklad: splátky jistiny stávajících úvěrů z výkazů neznáme. Základní DSCR počítá "
                   "s vykázanými úroky a anuitou nového úvěru; konzervativní varianta navíc se splacením "
                   "krátkodobých bankovních úvěrů do 1 roku.")

        st.subheader("Navržené kovenanty")
        st.markdown("\n".join(f"- {c_}" for c_ in a.covenants))

        if a.data_warnings:
            with st.expander(f"Upozornění k datům ({len(a.data_warnings)})"):
                st.markdown("\n".join(f"- {w}" for w in a.data_warnings))

with tab_memo:
    a = st.session_state.get("analysis")
    loan = st.session_state.get("loan")
    if a is None:
        st.info("Memo lze vygenerovat až po úspěšné analýze (záložka Analýza).")
    else:
        st.write("Memo napíše AI z hotových, spočítaných hodnot. Každé číslo se ověřuje proti podkladům; "
                 "neověřená čísla jsou :orange-background[zvýrazněna].")
        if DEMO:
            stored: demo.StoredMemo | None = st.session_state.get("memo")
            if stored is None:
                st.info("Pro tuto firmu není v demu uložené memo. V plné verzi se generuje tlačítkem (placené volání AI).")
            else:
                ml = stored.meta.get("loan") or {}
                st.caption(f"Uložené memo z běhu {stored.meta.get('generated_at', '?')}, model "
                           f"`{stored.meta.get('model', '?')}`, úvěr {fmt_num(ml.get('amount'))} tis. Kč, "
                           f"{ml.get('years', '?')} let, {fmt_num(ml.get('rate_pct'), 2)} % p. a.")
                if loan and ml and (ml.get("amount"), ml.get("years"), ml.get("rate_pct")) != \
                        (loan.amount, loan.years, loan.rate_pct):
                    st.warning("Memo bylo vygenerováno pro jiné parametry úvěru, než jsou zadány vlevo. "
                               "Záložka Analýza odpovídá zadaným parametrům, memo ne.")
                v = stored.validation
                if v:
                    c = st.columns(3)
                    c[0].metric("Čísel v textu", v.get("numbers", 0))
                    c[1].metric("Ověřeno", v.get("verified", 0))
                    c[2].metric("Neověřeno / věty bez zdroje",
                                f"{v.get('unverified', 0)} / {v.get('sentences_without_citation', 0)}")
                d1, d2 = st.columns(2)
                if stored.docx:
                    d1.download_button("Stáhnout DOCX", stored.docx.read_bytes(),
                                       file_name=f"credit_memo_{a.profile.ico}.docx",
                                       mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                d2.download_button("Stáhnout Markdown", stored.markdown.encode("utf-8"),
                                   file_name=f"credit_memo_{a.profile.ico}.md", mime="text/markdown")
                st.markdown(re.sub(r"==([^=]+)==", r":orange-background[\1]", stored.markdown))
        elif st.button("Vygenerovat credit memo (placené volání AI)", type="primary"):
            from cmc.memo import generate as memo_gen
            llm.reset_usage()
            with st.status("Generuji memo…", expanded=True) as status:
                try:
                    memo = memo_gen.generate(a, result, loan, progress=lambda m: status.write(m))
                    st.session_state["memo"] = memo
                    status.update(label="Memo vygenerováno", state="complete", expanded=False)
                except Exception as exc:
                    status.update(label="Generování selhalo", state="error")
                    st.error(f"{type(exc).__name__}: {exc}")
            st.session_state["usage"] = llm.usage.summary()
        memo = None if DEMO else st.session_state.get("memo")
        if memo is not None and memo.out_dir and a.profile.ico in str(memo.out_dir):
            v = memo.validation
            c = st.columns(3)
            c[0].metric("Čísel v textu", v["numbers"])
            c[1].metric("Ověřeno", v["verified"])
            c[2].metric("Neověřeno / věty bez zdroje", f"{v['unverified']} / {v['sentences_without_citation']}")
            d1, d2 = st.columns(2)
            d1.download_button("Stáhnout DOCX", (memo.out_dir / "memo.docx").read_bytes(),
                               file_name=f"credit_memo_{a.profile.ico}.docx",
                               mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            d2.download_button("Stáhnout Markdown", memo.markdown.encode("utf-8"),
                               file_name=f"credit_memo_{a.profile.ico}.md", mime="text/markdown")
            st.markdown(re.sub(r"==([^=]+)==", r":orange-background[\1]", memo.markdown))
            st.caption(f"Uloženo do `{memo.out_dir}`")

with tab_run:
    u = st.session_state.get("usage") or {}
    st.subheader("Poslední běh")
    c = st.columns(3)
    c[0].metric("LLM volání (nová)", len(u.get("calls", [])))
    c[1].metric("Tokeny vstup / výstup", f"{u.get('total_input_tokens', 0):,} / {u.get('total_output_tokens', 0):,}"
                .replace(",", " "))
    c[2].metric("Cena", f"${u.get('total_cost_usd', 0):.3f}")
    if DEMO:
        st.info("Demo režim: žádná nová volání AI ani rejstříků. Extrakce a memo pocházejí z dřívějšího "
                "lokálního běhu (viz datum u mema).")
    st.caption(f"Model `{u.get('model', config.model_name())}`, poskytovatel `{u.get('provider', config.provider())}`. "
               "Výsledky extrakce se ukládají do cache – stejné PDF se nikdy nevytěžuje dvakrát.")
    timings = st.session_state.get("timings")
    if timings:
        st.subheader("Doba kroků")
        st.dataframe(pd.DataFrame(timings), hide_index=True, width="stretch")
    if u.get("prompt_versions"):
        st.write("Verze promptů:", u["prompt_versions"])
    if u.get("calls"):
        st.dataframe(pd.DataFrame(u["calls"]), hide_index=True, width="stretch")

    if result is not None:
        st.subheader(f"Historie běhů – {result.profile.name if result.profile else result.ico}")
        runs = demo.load_runs(result.ico) if DEMO else run_history.history(result.ico)
        if not runs:
            st.caption("Pro tuto firmu zatím není uložený žádný běh s voláním AI.")
        else:
            table = pd.DataFrame([r["summary"] for r in runs])
            st.dataframe(table, hide_index=True, width="stretch", column_config={
                c: st.column_config.NumberColumn(format="$%.3f") for c in ("Extrakce ($)", "Memo ($)", "Cena ($)")})
            c = st.columns(3)
            c[0].metric("Běhů", len(runs))
            c[1].metric("Tokeny vstup / výstup celkem",
                        f"{int(table['Tokeny vstup'].sum()):,} / {int(table['Tokeny výstup'].sum()):,}".replace(",", " "))
            c[2].metric("Cena celkem", f"${table['Cena ($)'].sum():.2f}")
            st.caption("Extrakce výkazů se ukládá do cache: běh, který ji načte z cache, za ni neplatí "
                       "(Extrakce = 0 $). Plnou cenu memo od nuly ukazuje první běh u firmy.")
            for r in runs:
                with st.expander(f"Volání v běhu {r['summary']['Běh']}"):
                    st.dataframe(pd.DataFrame(r["calls"]), hide_index=True, width="stretch")
