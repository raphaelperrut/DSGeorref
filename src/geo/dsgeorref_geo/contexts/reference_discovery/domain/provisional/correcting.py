"""A person's corrections (EPIC-054 Lote 3, D7): the `provisional-corrections` 1.0.0 file
asks for them, and a new version of the components applies them after those already there,
on the same photos and links, with `previous` naming the version corrected. Nothing is
recomputed and nothing earlier is lost: the old version stays as it was."""

from collections.abc import Mapping, Sequence
from typing import Any

from .document import components_document, parse_components
from .errors import ComponentsError
from .model import Correction

CORRECTIONS_VERSION = "1.0.0"
KEYS = {"schema_version", "by", "reason", "corrections"}
ITEM = {"kind", "nodes", "to", "reason"}


def parse_corrections(document: Mapping[str, Any], at: str) -> tuple[Correction, ...]:
    """Each correction with who asked (`by`), when (`at`, when the file is applied) and why
    (its own reason, else the file's)."""
    if not isinstance(document, Mapping) or set(document) != KEYS:
        raise ComponentsError("correções: campos inesperados ou ausentes")
    if document["schema_version"] != CORRECTIONS_VERSION or not document["corrections"]:
        raise ComponentsError("correções: versão inesperada ou lista vazia")
    found = []
    for raw in document["corrections"]:
        if not isinstance(raw, Mapping) or not set(raw) <= ITEM or "kind" not in raw:
            raise ComponentsError("correção: campos inesperados ou sem kind")
        reason = raw.get("reason") or document["reason"]
        nodes = tuple(str(n) for n in raw.get("nodes") or ())
        who = str(document["by"])
        found.append(Correction(str(raw["kind"]), nodes, raw.get("to"), who, at, str(reason)))
    return tuple(found)


def corrected_document(
    previous: Mapping[str, Any],
    previous_sha256: str,
    fixes: Sequence[Correction],
    head: Mapping[str, Any],
) -> dict[str, Any]:
    """`head`: components_id and created_at of the new version."""
    read = parse_components(previous)
    made = {
        **head,
        "input": previous["input"],
        "previous": {"components_id": read.components_id, "sha256": previous_sha256},
        "profile_sha256": previous["profile"]["sha256"],
        "budget": previous["budget"],
    }
    every = (*read.corrections, *fixes)
    return components_document(made, read.profile, read.photos, read.links, every)
