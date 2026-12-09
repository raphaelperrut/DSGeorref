"""A person's review of the marginal metadata of a photo (EPIC-048 Lote 2,
REQ-MTD-001): `metadata-review` 1.0.0.

A review names the version it reviews (`parent_sha256`, the SHA-256 of that
marginal-metadata file), its author, reason and date, and its changes, each once per
field (by position in the reviewed version):

- `accept`: the field, with its value, becomes `reviewed`;
- `reject`: the field becomes `rejected` (it stays, with its reading, as history);
- `edit`: the person types the text (`raw`); it is normalized like any reading and the
  field becomes `reviewed`, `manual`, confidence 1, in the same region. A text that does
  not normalize refuses the review: a reviewed field always has a value;
- `add`: a field the margins say and the reading missed (or the only way, with no OCR
  engine: a manual transcription), `reviewed`, `manual`, confidence 1.

Fields the review does not name keep their status. The result is a new version: parent
the reviewed one, review the author, reason and date. Nothing is ever overwritten, and
nothing here touches the georeferencing.
"""

import datetime
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError
from ..homography.fields import choice, field, integer
from .document import entry, method, parse_metadata
from .normalizing import FIELDS

REVIEW_SCHEMA_VERSION = "1.0.0"
ACTIONS = ("accept", "reject", "edit", "add")
KEYS = {"schema_version", "parent_sha256", "author", "reason", "created", "changes"}
SHAPES = {
    "accept": {"action", "field"},
    "reject": {"action", "field"},
    "edit": {"action", "field", "raw"},
    "add": {"action", "name", "raw", "region"},
}
MAX_CHANGES = 64


class ReviewRefused(GeoreferencingError):
    """The review does not fit the version it names."""


@dataclass(frozen=True)
class Review:
    parent_sha256: str
    author: str
    reason: str
    created: str
    changes: tuple[Mapping[str, Any], ...]


def _text(record: Mapping[str, Any], key: str, limit: int) -> str:
    value: str = field(record, key, str, "revisão")
    if not value.strip() or len(value) > limit:
        raise GeoreferencingError(f"revisão: {key} vazio ou com mais de {limit} caracteres")
    return value


def _change(record: Any, w: str) -> Mapping[str, Any]:
    if not isinstance(record, Mapping):
        raise GeoreferencingError(f"{w}: deve ser um objeto")
    action = choice(record, "action", w, ACTIONS)
    if set(record) != SHAPES[action]:
        raise GeoreferencingError(f"{w}: chaves de {action} inesperadas ou ausentes")
    if "field" in record:
        integer(record, "field", w, 0)
    if "raw" in record:
        _text(record, "raw", 1000)
    if action == "add":
        choice(record, "name", w, FIELDS)
        region = record["region"]
        if region is not None and not (isinstance(region, str) and region[:1] == "r"):
            raise GeoreferencingError(f"{w}: região fora da forma rNNN")
    return record


def parse_review(document: Any) -> Review:
    """Check a `metadata-review` 1.0.0 document (fail closed)."""
    if not isinstance(document, Mapping) or set(document) != KEYS:
        raise GeoreferencingError("revisão: chaves inesperadas ou ausentes")
    if document["schema_version"] != REVIEW_SCHEMA_VERSION:
        raise GeoreferencingError("revisão: fora do contrato metadata-review 1.0.0")
    parent = field(document, "parent_sha256", str, "revisão")
    if len(parent) != 64 or not set(parent) <= set("0123456789abcdef"):
        raise GeoreferencingError("revisão: parent_sha256 deve ser um SHA-256 em hexadecimal")
    created = field(document, "created", str, "revisão")
    try:
        datetime.date.fromisoformat(created)
    except ValueError as error:
        raise GeoreferencingError("revisão: created deve ser uma data YYYY-MM-DD") from error
    records = field(document, "changes", list, "revisão")
    if not 1 <= len(records) <= MAX_CHANGES:
        raise GeoreferencingError(f"revisão: de 1 a {MAX_CHANGES} mudanças")
    changes = tuple(_change(r, f"mudança {i}") for i, r in enumerate(records))
    named = [c["field"] for c in changes if "field" in c]
    if len(named) != len(set(named)):
        raise GeoreferencingError("revisão: um campo mudado mais de uma vez")
    return Review(
        parent, _text(document, "author", 120), _text(document, "reason", 500), created, changes
    )


def _reviewed(name: str, raw: str, region: str | None) -> dict[str, Any]:
    read = entry(name, raw, 1.0, method("manual"), region)
    if read["value"] is None:
        raise ReviewRefused(f"{name}: o texto digitado não se normaliza ({read['problem']})")
    return {**read, "status": "reviewed"}


def apply_review(parent: Mapping[str, Any], parent_sha256: str, review: Review) -> dict[str, Any]:
    """The new version: `parent` (a marginal-metadata document whose file has SHA-256
    `parent_sha256`) with the review's changes."""
    parse_metadata(parent)
    if review.parent_sha256 != parent_sha256:
        raise ReviewRefused("a revisão não é desta versão (parent_sha256)")
    fields = [dict(f) for f in parent["fields"]]
    for change in review.changes:
        action = change["action"]
        if action == "add":
            fields.append(_reviewed(change["name"], change["raw"], change["region"]))
            continue
        if change["field"] >= len(parent["fields"]):
            raise ReviewRefused(f"campo {change['field']} não existe nesta versão")
        old = fields[change["field"]]
        if action == "edit":
            fields[change["field"]] = _reviewed(old["name"], change["raw"], old["region"])
        elif action == "accept" and old["value"] is None:
            raise ReviewRefused(f"campo {change['field']} sem valor: edite em vez de aceitar")
        else:
            old["status"] = "reviewed" if action == "accept" else "rejected"
    document = {
        **parent,
        "parent_sha256": parent_sha256,
        "review": {"author": review.author, "reason": review.reason, "created": review.created},
        "fields": fields,
    }
    try:
        parse_metadata(document)
    except GeoreferencingError as error:
        raise ReviewRefused(f"a versão nova sairia fora do contrato: {error}") from error
    return document
