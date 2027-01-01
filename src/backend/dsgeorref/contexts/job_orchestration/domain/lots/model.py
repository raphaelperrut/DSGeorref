"""A lot of photos in the server's queue (EPIC-113 Lote 3, ADR-081).

A lot is one run of the scripts of infra/lots, for hours: one at a time, in order of arrival.
Pure domain: the same states are checked again by the table `jobs.lots`.
"""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

TRANSITIONS: Mapping[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled"}),
    # Back to queued: the server was turned off in the middle, and the lot goes on later.
    "running": frozenset({"queued", "succeeded", "failed", "cancelled"}),
    "failed": frozenset({"queued"}),
    "cancelled": frozenset({"queued"}),
    "succeeded": frozenset(),
}
WAITING = ("running", "queued")
PHOTO_TYPES = ("ast10", "other")
MAX_NAME, MIN_PHOTOS = 60, 2
FIRST_DECADE, LAST_DECADE = 1910, 2030
MIN_GSD, MAX_GSD = 0.05, 50.0
PHOTO = re.compile(r".+\.tiff?", re.IGNORECASE)


class LotError(Exception):
    """A refusal, with the Problem code the API answers and, when it helps, the field."""

    PUBLIC: ClassVar[dict[str, str]] = {
        "invalid_input": "validation_failed",
        "lot_not_found": "not_found",
        "project_not_found": "not_found",
        "folder_not_found": "not_found",
        "transition_not_allowed": "conflict",
        "lots_in_progress": "conflict",
        "review_changed": "conflict",
        "choice_changed": "conflict",
        "duplicate": "conflict",
        # what the person can put right, each with its own words on the screen
        "few_photos": "lot_refused",
        "inpe_email_missing": "lot_refused",
        "region_unknown": "lot_refused",
        "dialog_unavailable": "lot_refused",
        "not_reviewable": "lot_refused",
        "not_choosable": "lot_refused",
        "format_newer": "lot_refused",
        "folder_not_of_lot": "lot_refused",
        "folder_changed": "lot_refused",
        "authority_unavailable": "internal_error",
    }

    def __init__(self, code: str, field: str = "") -> None:
        if code not in self.PUBLIC:
            code = "authority_unavailable"
        self.code, self.field = code, field
        super().__init__(code)

    @property
    def public(self) -> str:
        return self.PUBLIC[self.code]

    @property
    def detail(self) -> str | None:
        if self.public != "lot_refused":
            return self.field or None
        # the only refusal of these that names a file, for the person to look at it
        return f"{self.code}:{self.field}" if self.code == "folder_changed" else self.code


@dataclass(frozen=True)
class LotRequest:
    """What a person says about the photos; everything else the system finds out."""

    name: str
    folder_entry: str
    gsd_m: float
    decade: int
    photo_type: str
    region: str | None = None  # a municipality or a map sheet, as the person writes it
    proceed: bool = False  # even without enough disk

    @classmethod
    def parse(cls, given: Mapping[str, Any]) -> "LotRequest":
        name = given.get("name")
        if not isinstance(name, str) or not 0 < len(name.strip()) <= MAX_NAME or "\x00" in name:
            raise LotError("invalid_input", "name")
        entry, gsd = given.get("folder_entry"), given.get("gsd_m")
        if not isinstance(entry, str) or not entry:
            raise LotError("invalid_input", "folderEntryId")
        if (
            isinstance(gsd, bool)
            or not isinstance(gsd, int | float)
            or not MIN_GSD <= gsd <= MAX_GSD
        ):
            raise LotError("invalid_input", "gsdMeters")
        decade, kind = given.get("decade"), given.get("photo_type")
        if type(decade) is not int or decade % 10 or not FIRST_DECADE <= decade <= LAST_DECADE:
            raise LotError("invalid_input", "decade")
        if kind not in PHOTO_TYPES:
            raise LotError("invalid_input", "photoType")
        region, proceed = _wishes(given)
        return cls(name.strip(), entry, float(gsd), decade, kind, region, proceed)


def _wishes(given: Mapping[str, Any]) -> tuple[str | None, bool]:
    """What a person may add: the approximate place, and to go on without enough disk."""
    region, proceed = given.get("region"), given.get("proceed", False)
    if region is not None and (not isinstance(region, str) or not 0 < len(region) <= 120):
        raise LotError("invalid_input", "region")
    if type(proceed) is not bool:
        raise LotError("invalid_input", "proceedWithoutSpace")
    return region, proceed


def move(current: str, target: str) -> str:
    if target not in TRANSITIONS.get(current, frozenset()):
        raise LotError("transition_not_allowed")
    return target


def folder_name(name: str) -> str:
    """The name as a folder any Windows accepts: letters without accents, digits, dot, dash."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9.-]+", "_", plain).strip("._-")[:40].rstrip("._-")
    reserved = re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", text)
    return f"lote_{text}" if not text or reserved else text
