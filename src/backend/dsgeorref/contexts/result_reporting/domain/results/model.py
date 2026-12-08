"""The ImageResult 1.0.0 (BC-012, EPIC-030 Lote 3, REQ-EPIC-037).

Every image of a lot has one result, success or failure: the image (id, name, relative
directory and relative path, registered SHA-256), the attempt that produced the result,
the status, the diagnostic of a failure in the taxonomy's words (FailureDiagnostic 2.0.0)
and the lineage (the SHA-256 of the homography candidate and of the provenance document
and, from 1.1.0 (EPIC-044 Lote 3), of the provenance of the render that made its COGs:
only an accepted image is ever rendered).

Statuses and invariants (fail closed):
- `accepted` and `reviewable`: the SGV judged an estimated homography; no diagnostic
  (review is not a failure); attempt, candidate and provenance are known;
- `rejected`: the SGV rejected an estimated homography; the diagnostic is of the
  verification stage; attempt, candidate and provenance are known;
- `failed`: the image could not be georeferenced (input, matching, execution...); the
  diagnostic says why and is never of the verification stage;
- `cancelled`: the image was not processed; no diagnostic and no lineage.
A file that is missing or changed since it was registered is `failed` with
`input.unavailable`, whatever the run said.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..diagnostics import parse_diagnostic
from ..taxonomy import Taxonomy, TaxonomyError

RESULT_SCHEMA_VERSION = "1.1.0"  # 1.1.0: lineage.render_provenance_sha256 (EPIC-044)
STATUSES = ("accepted", "reviewable", "rejected", "failed", "cancelled")
KEYS = ("schema_version", "image", "attempt", "status", "diagnostic", "lineage")
IMAGE_KEYS = ("id", "name", "directory", "relative_path", "sha256")
LINEAGE_KEYS = ("candidate_sha256", "provenance_sha256", "render_provenance_sha256")
NO_LINEAGE: dict[str, str | None] = dict.fromkeys(LINEAGE_KEYS)
HEX64 = re.compile(r"^[a-f0-9]{64}$")


class ResultError(ValueError):
    """A result that breaks its contract: it is never reported."""


@dataclass(frozen=True)
class Image:
    """An image of the lot, by its path relative to the lot's root."""

    id: str
    relative_path: str
    sha256: str

    @property
    def name(self) -> str:
        return self.relative_path.rsplit("/", 1)[-1]

    @property
    def directory(self) -> str:
        return self.relative_path.rsplit("/", 1)[0] if "/" in self.relative_path else ""

    def document(self) -> dict[str, str]:
        return {
            "id": self.id,
            "name": self.name,
            "directory": self.directory,
            "relative_path": self.relative_path,
            "sha256": self.sha256,
        }


def image(image_id: str, relative_path: str, sha256: str) -> Image:
    """An image, refused when its path is not relative to the lot's root."""
    parts = relative_path.split("/")
    if (
        not image_id
        or relative_path.startswith("/")
        or "\\" in relative_path
        or re.match(r"^[A-Za-z]:", relative_path)
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise ResultError(f"imagem {image_id!r}: caminho relativo inválido: {relative_path!r}")
    if not HEX64.match(sha256):
        raise ResultError(f"imagem {image_id}: SHA-256 inválido")
    return Image(image_id, relative_path, sha256)


def _lineage(lineage: Mapping[str, Any]) -> dict[str, str | None]:
    if not isinstance(lineage, Mapping) or set(lineage) != set(LINEAGE_KEYS):
        raise ResultError(f"lineage: chaves devem ser exatamente {', '.join(LINEAGE_KEYS)}")
    for key in LINEAGE_KEYS:
        value = lineage[key]
        if value is not None and not (isinstance(value, str) and HEX64.match(value)):
            raise ResultError(f"lineage: {key} deve ser um SHA-256 ou null")
    return {key: lineage[key] for key in LINEAGE_KEYS}


# Per status: (attempt and lineage known, no lineage, diagnostic stage rule, message).
# The stage rule is "none" (no diagnostic), "verification" or "other" (any other stage).
RULES = {
    "accepted": (True, False, "none", "accepted: sem diagnóstico, com tentativa e lineage"),
    "reviewable": (True, False, "none", "reviewable: sem diagnóstico, com tentativa e lineage"),
    "rejected": (True, False, "verification", "rejected: diagnóstico da verificação (SGV)"),
    "failed": (False, False, "other", "failed: diagnóstico que não seja da verificação"),
    "cancelled": (False, True, "none", "cancelled: sem diagnóstico e sem lineage"),
}


def _check(status: str, attempt: str | None, diagnostic: Any, lineage: Mapping[str, Any]) -> None:
    if status not in RULES:
        raise ResultError(f"status desconhecido: {status}")
    known, empty, rule, message = RULES[status]
    values = [lineage[k] for k in LINEAGE_KEYS[:2]]
    if lineage["render_provenance_sha256"] is not None and status != "accepted":
        raise ResultError(f"{status}: só imagem aceita tem saída renderizada")
    stage = None if diagnostic is None else diagnostic["stage"]
    stage_ok = {
        "none": stage is None,
        "verification": stage == "verification",
        "other": stage not in (None, "verification"),
    }[rule]
    if (
        not stage_ok
        or (known and (attempt is None or None in values))
        or (empty and values != [None, None])
    ):
        raise ResultError(message)


def result(
    of: Image,
    status: str,
    attempt: str | None,
    diagnostic: Mapping[str, Any] | None,
    lineage: Mapping[str, Any],
) -> dict[str, Any]:
    """The ImageResult of an image, checked against the invariants of its status."""
    checked = _lineage(lineage)
    _check(status, attempt, diagnostic, checked)
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "image": of.document(),
        "attempt": attempt,
        "status": status,
        "diagnostic": None if diagnostic is None else dict(diagnostic),
        "lineage": checked,
    }


def parse_result(document: Any, taxonomy: Taxonomy) -> dict[str, Any]:
    """A stored result, checked: shape, image, status invariants and the diagnostic
    against the taxonomy version it declares."""
    if not isinstance(document, Mapping) or set(document) != set(KEYS):
        raise ResultError(f"resultado: chaves devem ser exatamente {', '.join(KEYS)}")
    if document["schema_version"] != RESULT_SCHEMA_VERSION:
        raise ResultError(f"resultado: schema_version deve ser {RESULT_SCHEMA_VERSION}")
    raw = document["image"]
    if not isinstance(raw, Mapping) or set(raw) != set(IMAGE_KEYS):
        raise ResultError(f"resultado.image: chaves devem ser exatamente {', '.join(IMAGE_KEYS)}")
    of = image(str(raw["id"]), str(raw["relative_path"]), str(raw["sha256"]))
    if dict(raw) != of.document():
        raise ResultError(f"resultado.image {of.id}: nome ou diretório não batem com o caminho")
    diagnostic = document["diagnostic"]
    if diagnostic is not None:
        try:
            diagnostic = parse_diagnostic(diagnostic, taxonomy)
        except TaxonomyError as error:
            raise ResultError(f"resultado {of.id}: {error}") from error
    attempt = document["attempt"]
    if attempt is not None and (not isinstance(attempt, str) or not attempt):
        raise ResultError(f"resultado {of.id}: tentativa inválida")
    built = result(of, str(document["status"]), attempt, diagnostic, document["lineage"])
    if built != dict(document):
        raise ResultError(f"resultado {of.id}: diverge do contrato")
    return built
