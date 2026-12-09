from cmc.memo import validate as v

CONTEXT = {
    "items": [
        {"label": "Tržby", "display": "256 959 tis. Kč", "ref": "[VZZ 2024, ř. I.]"},
        {"label": "EBITDA marže", "display": "9,0 %", "ref": "[Výpočet: EBITDA marže]"},
        {"label": "DSCR", "display": "2,06x", "ref": "[Výpočet: DSCR]"},
        {"label": "Úrokové krytí", "evidence": "úrokové krytí 1,28x (práh 2,0x)"},
        {"label": "Vlastní kapitál", "display": "−6 769 tis. Kč", "ref": "[Rozvaha 2023, ř. A.]"},
    ],
    "years": [2024, 2023],
}
ALLOWED = v.collect_allowed(CONTEXT)

GOOD = ("Tržby v roce 2024 dosáhly 256 959 tis. Kč [VZZ 2024, ř. I.] při EBITDA marži 9,0 % "
        "[Výpočet: EBITDA marže]. Pro forma DSCR činí 2,06x [Výpočet: DSCR], úrokové krytí 1,28x je pod "
        "prahem 2,0x [Výpočet: Úrokové krytí]. Vlastní kapitál byl záporný, −6 769 tis. Kč [Rozvaha 2023, ř. A.].")


def test_correct_text_has_no_findings():
    rep = v.validate(GOOD, ALLOWED)
    assert rep.ok, rep.errors_for_prompt()
    assert rep.numbers == 6 and rep.verified == 6


def test_planted_number_is_detected():
    bad = GOOD.replace("2,06x", "2,61x")
    rep = v.validate(bad, ALLOWED)
    assert [u.text for u in rep.unverified] == ["2,61"]
    marked = v.highlight_unverified(bad, rep)
    assert "==2,61==x" in marked and marked.count("==") == 2


def test_sentence_without_citation_is_detected():
    rep = v.validate("Tržby dosáhly 256 959 tis. Kč. Firma vznikla v roce 2016.", ALLOWED)
    assert len(rep.sentences_without_citation) == 1 and rep.unverified == []


def test_rounding_of_last_digit_tolerated_but_not_more():
    assert v.validate("DSCR je 2,1x [Výpočet: DSCR].", ALLOWED).ok  # 2,06 rounded
    assert not v.validate("DSCR je 2,2x [Výpočet: DSCR].", ALLOWED).ok


def test_citation_contents_and_years_are_not_numbers():
    rep = v.validate("Viz [MPO, NACE 28] a [Rozvaha 2024, ř. C.II.2.] v roce 2024.", ALLOWED)
    assert rep.numbers == 0 and rep.ok


def test_table_rows_are_skipped():
    assert v.validate("| Tržby | 999 999 |\n| EBITDA | 1 |", ALLOWED).ok


def test_save_summary(tmp_path):
    reps = {"a": v.validate(GOOD, ALLOWED), "b": v.validate("Zisk 5 tis. Kč.", ALLOWED)}
    s = v.save(tmp_path / "validation.json", reps)
    assert s["numbers"] == 7 and s["unverified"] == 1 and s["sentences_without_citation"] == 1


def test_ordinal_in_company_name_is_not_a_number():
    from cmc.memo import validate as V
    rep = V.validate("Klientem je 1.zemědělská a.s. Chorušice. Tržby jsou 5 000 tis. Kč [VZZ 2025, ř. I.].", {5000.0})
    assert rep.numbers == 1 and rep.verified == 1 and rep.sentences_without_citation == []


def test_dates_need_no_citation():
    from cmc.memo import validate as V
    rep = V.validate("Poslední závěrka je za hospodářský rok končící 31. 3. 2022. Došla 14. 9. 2026.", set())
    assert rep.numbers == 0 and rep.sentences_without_citation == [] and rep.unverified == []
    rep = V.validate("DSCR je 1,5x.", set())  # decimals are still amounts
    assert rep.numbers == 1 and rep.unverified
