"""Credit Memo Copilot – Streamlit UI (phase 5 preview: Data tab).

Run: uv run streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import csv
from datetime import date

import pandas as pd
import streamlit as st

from cmc import config, llm, pipeline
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

samples = sample_companies()
labels = ["— vlastní IČO —"] + [f"{r['name']} ({r['ico']})" for r in samples]
choice = st.sidebar.selectbox("Firma ze vzorku", labels)
default_ico = "" if choice == labels[0] else samples[labels.index(choice) - 1]["ico"]

with st.sidebar.form("inputs"):
    ico = st.text_input("IČO", value=default_ico, max_chars=10, placeholder="např. 05516269")
    st.markdown("**Požadovaný úvěr**")
    amount = st.number_input("Částka (tis. Kč)", min_value=0.0, value=5000.0, step=500.0)
    purpose = st.text_input("Účel", value="provozní úvěr")
    c1, c2 = st.columns(2)
    years_loan = c1.number_input("Splatnost (roky)", min_value=1, max_value=30, value=5)
    rate = c2.number_input("Sazba (% p. a.)", min_value=0.0, max_value=30.0, value=6.5, step=0.25)
    st.markdown("**Zdroje**")
    use_registry = st.checkbox("Stáhnout závěrky ze Sbírky listin", value=True)
    n_years = st.slider("Počet let závěrek", 1, 5, 3)
    uploads = st.file_uploader("Nebo nahrát závěrky (PDF)", type=["pdf"], accept_multiple_files=True)
    extract = st.checkbox("Vytěžit výkazy pomocí AI (placené volání)", value=True,
                          help="Již vytěžená PDF se berou z cache a nic nestojí.")
    submitted = st.form_submit_button("Načíst data", type="primary", width="stretch")

st.sidebar.caption(f"Model: `{config.model_name()}` · poskytovatel: `{config.provider()}`")

if submitted:
    llm.reset_usage()
    with st.status("Načítám data…", expanded=True) as status:
        result = pipeline.gather(
            ico, years=n_years, uploads=[(u.name, u.getvalue()) for u in uploads or []],
            use_registry=use_registry, extract=extract, progress=lambda m: status.write(m),
        )
        status.update(label="Data načtena" if not result.errors else "Načteno s chybami",
                      state="complete" if not result.errors else "error", expanded=False)
    st.session_state["result"] = result
    st.session_state["usage"] = llm.usage.summary()
    st.session_state["loan"] = LoanRequest(amount=amount, purpose=purpose, years=int(years_loan), rate_pct=rate)

result: pipeline.DataResult | None = st.session_state.get("result")

st.markdown(":orange[**NÁVRH – vygenerováno AI, vyžaduje kontrolu analytika**]")
if result is None:
    st.title("Credit Memo Copilot")
    st.info("Zadejte IČO vlevo (nebo vyberte firmu ze vzorku) a klikněte na **Načíst data**.")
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
        rows = []
        for f in FIELDS:
            row = {"Výkaz": "Rozvaha" if f.kind == "rozvaha" else "VZZ", "Položka": f.label}
            for s in stmts:
                row[str(s.year)] = fmt_num(getattr(s, f.name))
            rows.append(row)
        check_row = {"Výkaz": "Kontrola", "Položka": "Účetní identity"}
        for c_ in result.checks:
            check_row[str(c_.year)] = "✅ v pořádku" if c_.passed else "❌ nesoulad"
        rows.append(check_row)
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=38 * len(rows))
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

with tab_analysis:
    st.info("Finanční analýza (ukazatele, IN05, DSCR, rizikové signály, stupeň A–E) přibude ve fázi 3.")
    loan: LoanRequest | None = st.session_state.get("loan")
    if loan:
        st.write(f"Zadaný úvěr: {fmt_num(loan.amount)} tis. Kč, {loan.purpose}, {loan.years} let, "
                 f"{fmt_num(loan.rate_pct, 2)} % p. a. [Vstup analytika]")

with tab_memo:
    st.info("Návrh credit memo a export do DOCX přibude ve fázi 4.")

with tab_run:
    u = st.session_state.get("usage") or {}
    st.subheader("Poslední běh")
    c = st.columns(3)
    c[0].metric("LLM volání (nová)", len(u.get("calls", [])))
    c[1].metric("Tokeny vstup / výstup", f"{u.get('total_input_tokens', 0):,} / {u.get('total_output_tokens', 0):,}"
                .replace(",", " "))
    c[2].metric("Cena", f"${u.get('total_cost_usd', 0):.3f}")
    st.caption(f"Model `{u.get('model', config.model_name())}`, poskytovatel `{u.get('provider', config.provider())}`. "
               "Výsledky extrakce se ukládají do cache – stejné PDF se nikdy nevytěžuje dvakrát.")
    if u.get("prompt_versions"):
        st.write("Verze promptů:", u["prompt_versions"])
    if u.get("calls"):
        st.dataframe(pd.DataFrame(u["calls"]), hide_index=True, width="stretch")
