"""Which result of a photograph counts, when more than one lot of a project has it (EPIC-070,
ADR-092 D2).

The Owner decided: the best one, and not the last. First what the verifier accepted, then what a
person approved, then what still waits for a person; a refused one never counts. Among equals, the
smallest error; when errors are as good as the same, the last one made. One whose folder is gone
counts only when there is no other. A person may say otherwise, and then that is the one.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from math import cos, hypot, inf, radians
from typing import Any
from uuid import UUID

from .model import LotError
from .outline import METRES_PER_DEGREE

ACCEPTED, APPROVED, REVIEW, REFUSED = "accepted", "approved", "review", "refused"
STANDINGS = (ACCEPTED, APPROVED, REVIEW)  # the best first; a refused one is not among them
ONLY, CHOSEN, VERDICT, ERROR = "only", "chosen", "verdict", "error"
RECENT, FOLDER, NONE = "recent", "folder", "none"
VERSION = "1.0.0"


@dataclass(frozen=True)
class Result:
    lot_id: UUID
    photo: str
    standing: str
    error_m: float | None
    ended_at: datetime
    missing: bool  # its folder is not there

    @property
    def key(self) -> tuple[UUID, str]:
        return self.lot_id, self.photo


def parse_profile(document: Any) -> float:
    """Up to how many metres two errors are as good as the same."""
    keys = {"schema_version", "profile_id", "provisional", "note", "same_within_m"}
    if not isinstance(document, dict) or set(document) != keys:
        raise ValueError("perfil do resultado vigente fora do formato")
    within = document["same_within_m"]
    if document["schema_version"] != VERSION or isinstance(within, bool):
        raise ValueError("perfil do resultado vigente de outra versão")
    if not isinstance(within, int | float) or not 0 <= within <= 100:
        raise ValueError("same_within_m entre 0 e 100")
    return float(within)


def photograph(facts: Mapping[str, Any]) -> str | None:
    """The SHA-256 of the photograph a GeoTIFF came from, as its own record says."""
    links = (facts.get("origin") or {}).get("links", [])
    wanted = (k["sha256"] for k in links if (k["step"], k["role"]) == ("render", "target"))
    return next(wanted, None)


def standing(state: str, decision: str | None) -> str:
    """Of the verdict and what a person decided about it."""
    if state == "ready":
        return ACCEPTED
    return decision if decision in (APPROVED, REFUSED) else REVIEW


def _error(result: Result) -> float:
    return inf if result.error_m is None else result.error_m


def best(
    results: Sequence[Result], chosen: tuple[UUID, str] | None, same_within_m: float
) -> tuple[Result | None, str]:
    """The one that counts, and why. `chosen`: the one a person said, if it is still there."""
    usable = [r for r in results if r.standing != REFUSED]
    if not usable:
        return None, NONE
    if picked := next((r for r in usable if r.key == chosen), None):
        return picked, CHOSEN
    there = [r for r in usable if not r.missing] or usable
    if len(there) == 1:
        alone = ONLY if len(results) == 1 else VERDICT
        return there[0], FOLDER if len(usable) > 1 else alone
    return _first(there, same_within_m)


def _first(there: Sequence[Result], same_within_m: float) -> tuple[Result, str]:
    rank = min(STANDINGS.index(r.standing) for r in there)
    equals = [r for r in there if STANDINGS.index(r.standing) == rank]
    least = min(map(_error, equals))
    near = [r for r in equals if _error(r) <= least + same_within_m]
    found = max(near, key=lambda r: (r.ended_at, str(r.lot_id), r.photo))
    return found, VERDICT if len(equals) == 1 else ERROR if len(near) == 1 else RECENT


def apart(one: Sequence[float] | None, other: Sequence[float] | None) -> float | None:
    """Metres, on average, between the corners of two grounds: west, south, east, north."""
    if one is None or other is None:
        return None
    wide = METRES_PER_DEGREE * cos(radians((one[1] + one[3]) / 2))
    far = [hypot((one[x] - other[x]) * wide, (one[y] - other[y]) * METRES_PER_DEGREE)
           for x in (0, 2) for y in (1, 3)]  # fmt: skip
    return round(sum(far) / 4, 1)


def choosable(results: Sequence[Result], key: tuple[UUID, str]) -> None:
    """There is another to choose from, and nobody refused this one."""
    mine = next((r for r in results if r.key == key), None)
    if mine is None or mine.standing == REFUSED or len(results) < 2:
        raise LotError("not_choosable")


def same(seen: int | None, last: Mapping[str, Any] | None) -> None:
    """`seen`: the last choice about this photograph that the person had on the screen."""
    if seen != (last["number"] if last else None):
        raise LotError("choice_changed")
