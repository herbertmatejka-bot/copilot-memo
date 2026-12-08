"""memo.md -> memo.docx (plan 5.3): headings, tables, bold, unverified numbers highlighted yellow,
header "NÁVRH – vygenerováno AI, vyžaduje kontrolu analytika", date and model version."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.shared import Pt, RGBColor

DRAFT = "NÁVRH – vygenerováno AI, vyžaduje kontrolu analytika"
_INLINE = re.compile(r"(\*\*[^*]+\*\*|==[^=]+==|`[^`]+`)")


def _add_inline(par, text: str) -> None:
    for part in _INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            par.add_run(part[2:-2]).bold = True
        elif part.startswith("==") and part.endswith("=="):
            run = par.add_run(part[2:-2])
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        elif part.startswith("`") and part.endswith("`"):
            run = par.add_run(part[1:-1])
            run.font.name = "Consolas"
        else:
            par.add_run(part)


def _table(doc, rows: list[str]) -> None:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    cells = [r for r in cells if not all(re.fullmatch(r":?-{3,}:?", c) for c in r)]  # drop separator
    if not cells:
        return
    ncol = max(len(r) for r in cells)
    t = doc.add_table(rows=len(cells), cols=ncol)
    t.style = "Light Grid Accent 1"
    for i, r in enumerate(cells):
        for j in range(ncol):
            cell = t.cell(i, j)
            cell.text = ""
            _add_inline(cell.paragraphs[0], r[j] if j < len(r) else "")
            for run in cell.paragraphs[0].runs:
                run.font.size = Pt(8.5)
                if i == 0:
                    run.bold = True
    doc.add_paragraph()


def export(markdown: str, path: Path, *, model: str = "") -> Path:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    header = doc.sections[0].header.paragraphs[0]
    run = header.add_run(f"{DRAFT} · {date.today().day}. {date.today().month}. {date.today().year}"
                         + (f" · model {model}" if model else ""))
    run.font.size = Pt(8)
    run.font.color.rgb = RGBColor(0xC0, 0x50, 0x00)

    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("|"):
            block = []
            while i < len(lines) and lines[i].startswith("|"):
                block.append(lines[i])
                i += 1
            _table(doc, block)
            continue
        if line.startswith("# "):
            doc.add_heading(line[2:].strip(), level=0)
        elif line.startswith("## "):
            doc.add_heading(line[3:].strip(), level=1)
        elif line.startswith("### "):
            doc.add_heading(line[4:].strip(), level=2)
        elif re.match(r"^\s*[-*] ", line):
            _add_inline(doc.add_paragraph(style="List Bullet"), re.sub(r"^\s*[-*] ", "", line))
        elif line.strip():
            _add_inline(doc.add_paragraph(), line.strip())
        i += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path
