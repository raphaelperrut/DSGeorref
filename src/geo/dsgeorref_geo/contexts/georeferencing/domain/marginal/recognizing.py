"""Which field a line read from a margin speaks of (EPIC-048 Lote 2, REQ-MTD-001).

Pure rules over the lines an OCR engine read from one region, each line with its mean
confidence (0 to 1). In each line, in this order, a span is taken for:

- `scale`: `1:N` or `1/N`;
- `photo_number`, `roll`, `flight_line`, `project`: a keyword (`FOTO`, `Nº`, `ROLO`,
  `FAIXA`, `FX`, `PROJETO`, …) and the word after it;
- `focal_length_mm`: a keyword (`F`, `FOCAL`, `DIST. FOCAL`) and a number, or a number in
  mm or cm;
- `altitude_m`: a keyword (`H`, `ALT`, `ALTITUDE`, `ALTURA`) and a number, or a number in
  feet;
- `date`: day/month/year, ISO or a month name;
- `time`: `HH:MM` or `10h35`.

What is left of a line with at least two letters or digits is `free_text`. A field
named twice keeps its most confident reading; the others become free text. Lines under
`MIN_CONFIDENCE` are noise (a fiducial cross read as letters) and are dropped. Every
proposal keeps the raw span: a span that does not normalize is still proposed, with a
null value and its reason (see document.entry), never guessed.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .normalizing import FIELDS

MIN_CONFIDENCE = 0.2
MAX_PROPOSALS = 64
_NUMBER = r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?"
_WORD = r"([A-Z0-9][\w\-/.]*\w|[A-Z0-9])"
_MONTH = (
    r"JAN\w*|FE[VB]\w*|MAR\w*|AB?PR\w*|ABR\w*|MA[IY]\w*|JUN\w*|JUL\w*|AU?GO?\w*"
    r"|SE[TP]\w*|OU?C?T\w*|NOV\w*|DE[ZC]\w*"
)
RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern, re.IGNORECASE))
    for name, pattern in (
        ("scale", r"\b1\s*[:/]\s*\d{1,3}(?:[.,\s]\d{3})+(?![\d.,])|\b1\s*[:/]\s*\d+\b"),
        ("photo_number", rf"\b(?:FOTO|FOT\.|PHOTO|N[º°O]\.?|NR\.?)(?![A-Z])\s*[:=]?\s*{_WORD}"),
        ("roll", rf"\b(?:ROLO|ROLL)(?![A-Z])\s*[:=]?\s*{_WORD}"),
        ("flight_line", rf"\b(?:FAIXA|FX\.?|STRIP|LINHA)(?![A-Z])\s*[:=]?\s*{_WORD}"),
        ("project", rf"\b(?:PROJETO|PROJ\.?|PROJECT|OBRA)(?![A-Z])\s*[:=]?\s*{_WORD}"),
        (
            "focal_length_mm",
            rf"\b(?:DIST\.?\s*FOCAL|FOCAL|F)(?![A-Z])\s*[:=]\s*((?:{_NUMBER})\s*(?:MM|CM)?)",
        ),
        ("focal_length_mm", rf"\b((?:{_NUMBER})\s*(?:MM|CM))\b"),
        (
            "altitude_m",
            rf"\b(?:ALTITUDE|ALTURA|ALT\.?|H)(?![A-Z])\s*[:=]?\s*((?:{_NUMBER})\s*(?:KM|M|FT)?)\b",
        ),
        ("altitude_m", rf"\b((?:{_NUMBER})\s*(?:FT|PÉS|PES))\b"),
        ("date", r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b|\b[1-9]\d{3}-\d{1,2}(?:-\d{1,2})?\b"),
        ("date", rf"\b(?:\d{{1,2}}\s*(?:DE\s+)?)?(?:{_MONTH})\.?\s*(?:DE\s+)?\d{{2,4}}\b"),
        ("time", r"\b\d{1,2}\s*[:hH]\s*\d{2}(?:\s*[:mM]\s*\d{2})?\b"),
    )
)


@dataclass(frozen=True)
class Line:
    text: str
    confidence: float


@dataclass(frozen=True)
class Proposal:
    name: str
    raw: str
    confidence: float
    region: str | None


def _spans(line: Line, region: str | None) -> list[Proposal]:
    found, rest = [], line.text
    for name, rule in RULES:
        match = rule.search(rest)
        if match is None:
            continue
        raw = match.group(1) if match.groups() else match.group(0)
        found.append(Proposal(name, raw.strip(), line.confidence, region))
        rest = rest[: match.start()] + " " + rest[match.end() :]
    left = " ".join(rest.split())
    if sum(c.isalnum() for c in left) >= 2:
        found.append(Proposal("free_text", left, line.confidence, region))
    return found


def recognize(regions: Sequence[tuple[str | None, Sequence[Line]]]) -> list[Proposal]:
    """The proposals of the lines of every region, in field order (free text last, in
    reading order); a field named twice keeps its most confident reading."""
    every = [
        proposal
        for region, lines in regions
        for line in lines
        if line.confidence >= MIN_CONFIDENCE
        for proposal in _spans(line, region)
    ]
    best: dict[str, Proposal] = {}
    loose = []
    for proposal in every:
        kept = best.get(proposal.name)
        if proposal.name == "free_text":
            loose.append(proposal)
        elif kept is None or proposal.confidence > kept.confidence:
            if kept is not None:
                loose.append(Proposal("free_text", kept.raw, kept.confidence, kept.region))
            best[proposal.name] = proposal
        else:
            loose.append(Proposal("free_text", proposal.raw, proposal.confidence, proposal.region))
    named = [best[name] for name in FIELDS if name in best]
    return (named + loose)[:MAX_PROPOSALS]
