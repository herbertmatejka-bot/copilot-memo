"""Read-only demo snapshots (CMC_DEMO=1, e.g. a public deploy).

A snapshot is everything `pipeline.gather()` found for one company (profile, ISIR, filings,
extracted statements, checks, audit opinion) plus, optionally, the last generated memo. The demo
app loads snapshots instead of calling registries or the LLM; analysis (pure Python) still runs
live, so loan parameters and analyst corrections work without any paid call.

Layout: data/demo/{ico}/snapshot.json, data/demo/{ico}/memo/{memo.md, memo.docx, validation.json, meta.json}
Built by scripts/build_demo.py from the local cache and runs/.
"""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from cmc import config
from cmc.extraction.checks import CheckReport
from cmc.extraction.llm_extract import DocExtraction, ExtractionOutput
from cmc.models import CompanyProfile, FilingDocument, IsirResult, Statement
from cmc.pipeline import DataResult, DocResult

VERSION = 1


@dataclass
class StoredMemo:
    markdown: str
    validation: dict
    meta: dict  # loan, grade, model, generated_at
    docx: Path | None


def _dump_doc(dr: DocResult) -> dict:
    ext = dr.extraction
    return {
        "doc": dr.doc.model_dump(mode="json"),
        "files": [p.name for p in dr.files],
        "extraction": None if ext is None else {
            "doc_number": ext.doc_number, "pdf": ext.pdf, "pages_sent": ext.pages_sent,
            "output": ext.output.model_dump(mode="json"),
            "statements": [s.model_dump(mode="json") for s in ext.statements],
            "warnings": ext.warnings,
        },
        "ground_truth": {str(y): s.model_dump(mode="json") for y, s in dr.ground_truth.items()},
        "error": dr.error,
    }


def _load_doc(d: dict) -> DocResult:
    e = d["extraction"]
    return DocResult(
        doc=FilingDocument.model_validate(d["doc"]),
        files=[Path(n) for n in d["files"]],  # names only; the files themselves are not shipped
        extraction=None if e is None else DocExtraction(
            doc_number=e["doc_number"], pdf=e["pdf"], pages_sent=e["pages_sent"],
            output=ExtractionOutput.model_validate(e["output"]),
            statements=[Statement.model_validate(s) for s in e["statements"]], warnings=e["warnings"]),
        ground_truth={int(y): Statement.model_validate(s) for y, s in d["ground_truth"].items()},
        error=d["error"],
    )


def dump(data: DataResult) -> dict:
    return {
        "version": VERSION, "created_at": datetime.now().isoformat(timespec="seconds"),
        "ico": data.ico,
        "profile": data.profile.model_dump(mode="json") if data.profile else None,
        "isir": data.isir.model_dump(mode="json") if data.isir else None,
        "all_documents": [d.model_dump(mode="json") for d in data.all_documents],
        "docs": [_dump_doc(dr) for dr in data.docs],
        "statements": [s.model_dump(mode="json") for s in data.statements],
        "checks": [c.model_dump(mode="json") for c in data.checks],
        "warnings": data.warnings, "errors": data.errors, "audit": data.audit,
    }


def load(d: dict) -> DataResult:
    return DataResult(
        ico=d["ico"],
        profile=CompanyProfile.model_validate(d["profile"]) if d["profile"] else None,
        isir=IsirResult.model_validate(d["isir"]) if d["isir"] else None,
        all_documents=[FilingDocument.model_validate(x) for x in d["all_documents"]],
        docs=[_load_doc(x) for x in d["docs"]],
        statements=[Statement.model_validate(x) for x in d["statements"]],
        checks=[CheckReport.model_validate(x) for x in d["checks"]],
        warnings=list(d["warnings"]), errors=list(d["errors"]), audit=d.get("audit"),
    )


def save(data: DataResult, memo_dir: Path | None = None, root: Path | None = None,
         runs: list[dict] | None = None) -> Path:
    """Write the snapshot (and copy the memo files from a runs/ directory, if given)."""
    target = (root or config.DEMO_DIR) / data.ico
    target.mkdir(parents=True, exist_ok=True)
    (target / "snapshot.json").write_text(json.dumps(dump(data), ensure_ascii=False, indent=1), encoding="utf-8")
    memo_target = target / "memo"
    if memo_target.exists():
        shutil.rmtree(memo_target)
    if memo_dir is not None and (memo_dir / "memo.md").exists():
        memo_target.mkdir()
        for name in ("memo.md", "memo.docx", "validation.json"):
            if (memo_dir / name).exists():
                shutil.copy2(memo_dir / name, memo_target / name)
        meta = {}
        if (memo_dir / "run_meta.json").exists():
            run = json.loads((memo_dir / "run_meta.json").read_text(encoding="utf-8"))
            meta = {k: run.get(k) for k in ("loan", "grade", "model", "provider")}
        meta["generated_at"] = memo_dir.name  # runs/{ico}/{YYYYmmdd-HHMMSS}
        (memo_target / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    if runs is not None:  # run history (tokens, cost) for the Běh tab
        (target / "runs.json").write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
    return target


def load_runs(ico: str, root: Path | None = None) -> list[dict]:
    path = (root or config.DEMO_DIR) / ico / "runs.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def available(root: Path | None = None) -> list[dict]:
    """[{ico, name, has_memo}] for every stored snapshot, sorted by name."""
    out = []
    base = root or config.DEMO_DIR
    if not base.exists():
        return out
    for snap in base.glob("*/snapshot.json"):
        d = json.loads(snap.read_text(encoding="utf-8"))
        name = (d.get("profile") or {}).get("name") or d["ico"]
        out.append({"ico": d["ico"], "name": name, "has_memo": (snap.parent / "memo" / "memo.md").exists()})
    return sorted(out, key=lambda x: x["name"].lower())


def load_snapshot(ico: str, root: Path | None = None) -> DataResult | None:
    path = (root or config.DEMO_DIR) / ico / "snapshot.json"
    if not path.exists():
        return None
    return load(json.loads(path.read_text(encoding="utf-8")))


def load_memo(ico: str, root: Path | None = None) -> StoredMemo | None:
    d = (root or config.DEMO_DIR) / ico / "memo"
    if not (d / "memo.md").exists():
        return None
    read = lambda n: json.loads((d / n).read_text(encoding="utf-8")) if (d / n).exists() else {}  # noqa: E731
    return StoredMemo(markdown=(d / "memo.md").read_text(encoding="utf-8"), validation=read("validation.json"),
                      meta=read("meta.json"), docx=(d / "memo.docx") if (d / "memo.docx").exists() else None)
