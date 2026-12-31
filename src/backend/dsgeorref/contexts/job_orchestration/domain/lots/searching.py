"""What a person types to find a lot in the history (EPIC-037, ADR-089 D8). One field for all of
it: a map sheet, a photo, a project, a lot or a date."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime

from .model import LotError

MAX_SEARCH, MIN_INOM = 120, 4
WRITTEN = (
    re.compile(r"(?:(?:(?P<d>\d{1,2})[/.-])?(?P<m>\d{1,2})[/.-])?(?P<y>\d{4})"),
    re.compile(r"(?P<y>\d{4})-(?P<m>\d{1,2})(?:-(?P<d>\d{1,2}))?"),
)


def plain(text: str) -> str:
    """Without accents nor capitals, and one space where there is anything else. The database
    does the same (`adapters/lots/found.py`)."""
    marked = unicodedata.normalize("NFKD", text)
    letters = "".join(c for c in marked if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", letters.lower()).strip()


def sheet(text: str) -> str:
    """The MI or the INOM, however it is typed: `mi 2336`, `SE-22-X-D-I`, `se 22 x d i`."""
    return re.sub(r"[^A-Z0-9]", "", re.sub(r"^\s*(MI|INOM)\b", "", text.upper()))


@dataclass(frozen=True)
class Period:
    """A day, a month or a year: `start` is ISO text, as far as it was typed."""

    start: str
    since: datetime
    until: datetime


@dataclass(frozen=True)
class Search:
    words: str
    sheet: str
    period: Period | None

    @property
    def inom(self) -> str | None:
        return self.sheet if len(self.sheet) >= MIN_INOM else None


def _after(year: int, month: int | None, day: int | None) -> date:
    """The first day that is not in the day, month or year asked."""
    if day:
        return date.fromordinal(date(year, month or 1, day).toordinal() + 1)
    return date(year + month // 12, month % 12 + 1, 1) if month else date(year + 1, 1, 1)


def _period(text: str) -> Period | None:
    found = next((m for r in WRITTEN if (m := r.fullmatch(text.strip()))), None)
    year, month, day = (int(found[k] or 0) if found else 0 for k in ("y", "m", "d"))
    if not 1900 <= year < 2100:
        return None
    try:
        first, after = date(year, month or 1, day or 1), _after(year, month, day)
    except ValueError:
        return None
    # the days of the place where the server is, as the screens write them
    since, until = (datetime(d.year, d.month, d.day).astimezone() for d in (first, after))
    typed = 10 if day else 7 if month else 4
    return Period(first.isoformat()[:typed], since, until)


def search(text: str | None) -> Search | None:
    """None when nothing was asked: every lot."""
    if text is None:
        return None
    if len(text) > MAX_SEARCH or "\x00" in text:
        raise LotError("invalid_input", "search")
    words = plain(text)
    return Search(words, sheet(text), _period(text)) if words else None
