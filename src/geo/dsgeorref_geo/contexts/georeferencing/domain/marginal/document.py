"""The marginal metadata of a photo (EPIC-048 Lote 1, REQ-MTD-001): `marginal-metadata`
1.0.0.

What the margins of a photo say (frame number, roll, flight line, project, date, time,
focal length, altitude, scale, free text), each field with its value, the raw text it
came from, a confidence from 0 to 1, how it was read (`manual`, by a person, confidence
1; or `ocr`, by an engine named with its version), the region of the margin it was read
from (see regions.py) and its status: `proposed` (read, nobody checked it), `reviewed`
or `rejected` (by a person, in a review: Lote 2). A raw text that does not normalize
keeps a null value and says why (`problem`); it is never guessed.

The document names the photo (SHA-256 and size), the analysis mask it used (SHA-256 of
its analysis-mask.json) and the regions (SHA-256 of regions.json, or null when nothing
was cut). `parent_sha256` and `review` belong to the reviews (Lote 2): both null in a
first reading, where every field is proposed. Nothing here ever changes the
georeferencing: the metadata is a record beside the photo, never an input of the
matching, the candidate or the SGV.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError
from ..homography.fields import choice, field, integer, number, optional
from .normalizing import FIELDS, Unreadable, Value, check_value, collapse, normalize

METADATA_SCHEMA_VERSION = "1.0.0"
STATUSES = ("proposed", "reviewed", "rejected")
KEYS = {"schema_version", "photo", "mask_sha256", "regions_sha256", "parent_sha256"}
ENTRY = {"name", "value", "raw", "problem", "confidence", "method", "region", "status"}
MAX_FIELDS, MAX_RAW = 64, 1000
HEX = frozenset("0123456789abcdef")


@dataclass(frozen=True)
class Entry:
    name: str
    value: Value | None
    status: str
    confidence: float


@dataclass(frozen=True)
class MarginalMetadata:
    photo_sha256: str
    mask_sha256: str
    regions_sha256: str | None
    parent_sha256: str | None
    entries: tuple[Entry, ...]


def method(kind: str, engine: str | None = None, version: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "engine": engine, "version": version}


def entry(
    name: str, raw: str, confidence: float, how: Mapping[str, Any], region: str | None
) -> dict[str, Any]:
    """A proposed field from its raw text: the value when the text normalizes, else null
    and the reason."""
    try:
        value: Value | None = normalize(name, raw)
        problem = None
    except Unreadable as error:
        value, problem = None, str(error)
    return {
        "name": name,
        "value": value,
        "raw": collapse(raw)[:MAX_RAW],
        "problem": problem,
        "confidence": round(float(confidence), 4),
        "method": dict(how),
        "region": region,
        "status": "proposed",
    }


def metadata_document(
    photo: Mapping[str, Any],
    mask_sha256: str,
    regions_sha256: str | None,
    entries: list[dict[str, Any]],
) -> dict[str, Any]:
    """A first reading: no parent, no review, every field proposed."""
    document = {
        "schema_version": METADATA_SCHEMA_VERSION,
        "photo": {k: photo[k] for k in ("sha256", "width", "height")},
        "mask_sha256": mask_sha256,
        "regions_sha256": regions_sha256,
        "parent_sha256": None,
        "review": None,
        "fields": entries,
    }
    parse_metadata(document)
    return document


def _maybe_sha(record: Any, key: str, w: str) -> str | None:
    if isinstance(record, Mapping) and key in record and record[key] is None:
        return None
    return _sha(record, key, w)


def _sha(record: Any, key: str, w: str) -> str:
    value: str = field(record, key, str, w)
    if len(value) != 64 or not set(value) <= HEX:
        raise GeoreferencingError(f"{w}: {key} deve ser um SHA-256 em hexadecimal")
    return value


def _photo(record: Mapping[str, Any]) -> str:
    if set(record) != {"sha256", "width", "height"}:
        raise GeoreferencingError("foto: chaves inesperadas ou ausentes")
    integer(record, "width", "foto", 1)
    integer(record, "height", "foto", 1)
    return _sha(record, "sha256", "foto")


def _method(record: Any, w: str) -> tuple[str, float]:
    how = field(record, "method", Mapping, w)
    kind = choice(how, "kind", w, ("manual", "ocr"))
    named = [how.get("engine"), how.get("version")]
    if set(how) != {"kind", "engine", "version"} or (kind == "ocr") != all(
        isinstance(n, str) and n.strip() for n in named
    ):
        raise GeoreferencingError(f"{w}: ocr nomeia motor e versão; manual, nenhum")
    if kind == "manual" and named != [None, None]:
        raise GeoreferencingError(f"{w}: método manual sem motor nem versão")
    confidence = number(record, "confidence", w, 0.0, 1.0)
    if kind == "manual" and confidence != 1.0:
        raise GeoreferencingError(f"{w}: leitura manual tem confiança 1")
    return kind, confidence


def _entry(record: Any, w: str, regions: bool) -> Entry:
    if not isinstance(record, Mapping) or set(record) != ENTRY:
        raise GeoreferencingError(f"{w}: chaves inesperadas ou ausentes")
    name = choice(record, "name", w, FIELDS)
    raw = field(record, "raw", str, w)
    _, confidence = _method(record, w)
    status = choice(record, "status", w, STATUSES)
    region, value, problem = record["region"], record["value"], record["problem"]
    if region is not None and not (regions and isinstance(region, str) and region[:1] == "r"):
        raise GeoreferencingError(f"{w}: região sem regions.json ou fora da forma rNNN")
    if (value is None) == (problem is None) or len(raw) > MAX_RAW:
        raise GeoreferencingError(f"{w}: valor nulo exige problema, e só ele")
    if value is None and status == "reviewed":
        raise GeoreferencingError(f"{w}: campo revisado precisa de valor")
    if value is not None:
        try:
            check_value(name, value)
        except Unreadable as error:
            raise GeoreferencingError(f"{w}: {error}") from error
    return Entry(name, value, status, confidence)


def _review(document: Mapping[str, Any], parent: str | None) -> bool:
    review = optional(document, "review", "metadados")
    if (review is None) != (parent is None):
        raise GeoreferencingError("metadados: revisão e versão anterior andam juntas")
    if review is not None:
        if set(review) != {"author", "reason", "created"}:
            raise GeoreferencingError("metadados: revisão com chaves inesperadas")
        for key in ("author", "reason", "created"):
            if not field(review, key, str, "revisão").strip():
                raise GeoreferencingError(f"revisão: {key} vazio")
    return review is not None


def parse_metadata(document: Any) -> MarginalMetadata:
    """Check a `marginal-metadata` 1.0.0 document (fail closed)."""
    w = "metadados"
    if not isinstance(document, Mapping) or set(document) != KEYS | {"review", "fields"}:
        raise GeoreferencingError(f"{w}: chaves inesperadas ou ausentes")
    if document["schema_version"] != METADATA_SCHEMA_VERSION:
        raise GeoreferencingError(f"{w}: fora do contrato marginal-metadata 1.0.0")
    photo = _photo(field(document, "photo", Mapping, w))
    mask = _sha(document, "mask_sha256", w)
    regions = _maybe_sha(document, "regions_sha256", w)
    parent = _maybe_sha(document, "parent_sha256", w)
    reviewed = _review(document, parent)
    records = field(document, "fields", list, w)
    if len(records) > MAX_FIELDS:
        raise GeoreferencingError(f"{w}: mais de {MAX_FIELDS} campos")
    entries = tuple(_entry(r, f"campo {i}", regions is not None) for i, r in enumerate(records))
    named = [e.name for e in entries if e.name != "free_text"]
    if len(named) != len(set(named)):
        raise GeoreferencingError(f"{w}: campo repetido (só free_text pode repetir)")
    if not reviewed and any(e.status != "proposed" for e in entries):
        raise GeoreferencingError(f"{w}: sem revisão, todo campo é proposto")
    return MarginalMetadata(photo, mask, regions, parent, entries)
