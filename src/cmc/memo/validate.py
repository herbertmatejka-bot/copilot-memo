"""Number validator for LLM-written memo text (plan 5.2).

- Finds numbers in Czech format (space thousands separator, decimal comma, optional %, x, tis. Kč).
- Allowed values = every number that appears in the context passed to the prompt (display strings,
  evidence texts, years) – the model may only repeat numbers it was given.
- A number not in the allowed set (after normalisation, tolerating rounding of the last digit) is an
  UnverifiedNumber. Every sentence with a (non-year) number must carry a source tag "[...]".
- Citations themselves are not scanned (line codes like "ř. C.II." or "[MPO, NACE 28]").
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

# number: optional sign, digits with optional (nb)space thousands groups, optional decimal comma
# "1.zemědělská a.s." – a digit glued to a dot and a letter is part of a name, not an amount
# (Czech decimals use a comma)
NUMBER_RE = re.compile(r"(?<![\w,.])([−-]?\d{1,3}(?:[  ]\d{3})+(?:,\d+)?|[−-]?\d+(?:,\d+)?)(?!\d)(?!,\d)(?!\.[^\W\d_])")
CITATION_RE = re.compile(r"\[[^\[\]]*\]")
HIGHLIGHT_RE = re.compile(r"==([^=]+)==")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ\-*|])|\n+")


def parse_number(text: str) -> tuple[float, int]:
    """'12 345,6' -> (12345.6, 1 decimal)."""
    t = text.replace(" ", "").replace(" ", "").replace("−", "-")
    decimals = len(t.split(",")[1]) if "," in t else 0
    return float(t.replace(",", ".")), decimals


def collect_allowed(context: Any) -> set[float]:
    """All numbers found in any string of the (JSON-like) context."""
    out: set[float] = set()

    def walk(x: Any) -> None:
        if isinstance(x, str):
            for m in NUMBER_RE.finditer(CITATION_RE.sub(" ", x)):
                out.add(parse_number(m.group(1))[0])
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            out.add(float(x))

    walk(context)
    return out


def _is_allowed(value: float, decimals: int, allowed: Iterable[float]) -> bool:
    tol = 0.5 * 10 ** (-decimals) + 1e-9  # rounding of the last shown digit
    return any(abs(value - a) <= tol for a in allowed) or any(abs(-value - a) <= tol for a in allowed)


# calendar dates ("31. 3. 2022", "14. 9.") are treated like years: not amounts, no citation needed
DATE_RE = re.compile(r"(?<![\w,.])\d{1,2}\.\s?\d{1,2}\.(?:\s?\d{4})?(?!\d)")


def _is_year(value: float, decimals: int) -> bool:
    return decimals == 0 and 1990 <= value <= 2100


@dataclass
class UnverifiedNumber:
    text: str
    sentence: str


@dataclass
class ValidationReport:
    numbers: int = 0
    verified: int = 0
    sentences_with_numbers: int = 0
    unverified: list[UnverifiedNumber] = field(default_factory=list)
    sentences_without_citation: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.unverified and not self.sentences_without_citation

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ok"] = self.ok
        return d

    def errors_for_prompt(self) -> str:
        lines = [f"- číslo „{u.text}“ není v podkladech (věta: „{u.sentence[:120]}“)" for u in self.unverified]
        lines += [f"- věta s číslem nemá značku zdroje: „{s[:120]}“" for s in self.sentences_without_citation]
        return "\n".join(lines)


_ABBREVIATIONS = ("tis. Kč", "mil. Kč", "mld. Kč", "p. a.", "p. b.", "ř.", "č.", "tj.", "tzv.", "resp.", "např.",
                  "s. r. o.", "a. s.", "spol.", "str.")
_MASK = ""  # private-use characters never present in memo text
_DOT = ""


def split_sentences(text: str) -> list[str]:
    """Split into sentences without breaking citations or common Czech abbreviations."""
    masked: list[str] = []

    def keep(m: re.Match) -> str:
        masked.append(m.group(0))
        return f"{_MASK}{len(masked) - 1}{_MASK}"

    t = CITATION_RE.sub(keep, text)
    for abbr in _ABBREVIATIONS:
        t = t.replace(abbr, abbr.replace(".", _DOT))
    out = []
    for part in SENTENCE_RE.split(t):
        part = re.sub(rf"{_MASK}(\d+){_MASK}",lambda m: masked[int(m.group(1))], part).replace(_DOT, ".")
        if part.strip():
            out.append(part.strip())
    return out


def validate(text: str, allowed: set[float]) -> ValidationReport:
    rep = ValidationReport()
    for sentence in split_sentences(text):
        if not sentence or sentence.startswith("|"):  # code-generated table rows are not validated
            continue
        body = DATE_RE.sub(" ", CITATION_RE.sub(" ", HIGHLIGHT_RE.sub(r"\1", sentence)))
        needs_citation = False
        for m in NUMBER_RE.finditer(body):
            value, decimals = parse_number(m.group(1))
            if _is_year(value, decimals):
                continue
            rep.numbers += 1
            needs_citation = True
            if _is_allowed(value, decimals, allowed):
                rep.verified += 1
            else:
                rep.unverified.append(UnverifiedNumber(text=m.group(1), sentence=sentence))
        if needs_citation:
            rep.sentences_with_numbers += 1
        if needs_citation and not CITATION_RE.search(sentence):
            rep.sentences_without_citation.append(sentence)
    return rep


def highlight_unverified(text: str, report: ValidationReport) -> str:
    """Wrap unverified numbers in ==…== (rendered yellow in DOCX)."""
    for u in report.unverified:
        text = re.sub(rf"(?<![\w,=]){re.escape(u.text)}(?![\d=])(?!,\d)",f"=={u.text}==", text, count=1)
    return text


def save(path, reports: dict[str, ValidationReport]) -> dict:
    summary = {
        "chapters": {k: r.to_dict() for k, r in reports.items()},
        "numbers": sum(r.numbers for r in reports.values()),
        "verified": sum(r.verified for r in reports.values()),
        "unverified": sum(len(r.unverified) for r in reports.values()),
        "sentences_with_numbers": sum(r.sentences_with_numbers for r in reports.values()),
        "sentences_without_citation": sum(len(r.sentences_without_citation) for r in reports.values()),
    }
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary
