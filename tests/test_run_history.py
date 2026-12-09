import json

from cmc import run_history as rh


def call(label, inp, out, cost, cache=0):
    return {"label": label, "model": "m", "input_tokens": inp, "output_tokens": out,
            "cache_read_tokens": cache, "cost_usd": cost, "seconds": 1.0, "attempt": 1}


def write_run(root, ico, run_id, calls, **extra):
    d = root / ico / run_id
    d.mkdir(parents=True)
    (d / "run_meta.json").write_text(json.dumps({"model": "m", "provider": "p", "calls": calls} | extra),
                                     encoding="utf-8")
    return d


def test_summarize_splits_extraction_and_memo():
    s = rh.summarize({"model": "m", "provider": "p", "grade": "B", "calls": [
        call("extract 1 SL1", 1000, 100, 0.2), call("audit 1", 50, 5, 0.01),
        call("memo profile", 200, 300, 0.05), call("memo risks (oprava)", 10, 20, 0.004)]}, "20261209-145502")
    assert s["Běh"] == "09. 12. 2026 14:55" and s["Stupeň"] == "B" and s["Volání"] == 4
    assert s["Tokeny vstup"] == 1260 and s["Tokeny výstup"] == 425
    assert s["Extrakce ($)"] == 0.21 and s["Memo ($)"] == 0.054 and s["Cena ($)"] == 0.264


def test_summarize_cached_run_has_zero_extraction():
    s = rh.summarize({"calls": [call("memo summary", 2000, 1400, 0.018)]}, "20261209-151523")
    assert s["Extrakce ($)"] == 0 and s["Cena ($)"] == 0.018


def test_history_newest_first_and_skips_broken(tmp_path):
    write_run(tmp_path, "12345678", "20261209-145502", [call("extract x", 10, 1, 0.1)])
    write_run(tmp_path, "12345678", "20261209-151523", [call("memo loan", 5, 5, 0.01)], grade="A")
    (tmp_path / "12345678" / "broken").mkdir()
    (tmp_path / "12345678" / "broken" / "run_meta.json").write_text("{not json", encoding="utf-8")
    runs = rh.history("12345678", root=tmp_path)
    assert [r["id"] for r in runs] == ["20261209-151523", "20261209-145502"]
    assert runs[0]["summary"]["Stupeň"] == "A" and len(runs[1]["calls"]) == 1
    assert rh.history("00000000", root=tmp_path) == []


def test_record_writes_run_meta_only_with_calls(tmp_path):
    assert rh.record("12345678", [], root=tmp_path) is None
    path = rh.record("12345678", [call("extract x", 10, 1, 0.1)], extra={"note": "bez memo"}, root=tmp_path)
    meta = json.loads(path.read_text(encoding="utf-8"))
    assert meta["note"] == "bez memo" and meta["calls"][0]["label"] == "extract x"
    assert rh.history("12345678", root=tmp_path)[0]["summary"]["Cena ($)"] == 0.1
