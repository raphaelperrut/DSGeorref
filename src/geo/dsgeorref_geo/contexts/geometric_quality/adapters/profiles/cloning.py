"""`dsgeorref ops quality-profile-clone CUSTOM --official OFFICIAL --from ID@VERSION --id
NEW_ID [--version X.Y.Z] [--set GATE=ACCEPT,REJECT ...] [--min-inliers N] --by NAME
--reason TEXT` (EPIC-025 Lote 3, REQ-QUAL-004, decisions D2 and D5).

Builds an audited custom clone of a profile of the official registry (candidate or
official, never retired) and registers it in the custom registry: the parent's document
with the new id and version, lineage `custom` pointing at that exact parent (id, version,
SHA-256), author, date and justification, and only the requested changes. The clone rule
is checked before anything is written; every way the clone would loosen the parent is
listed and nothing is registered (exit 3). Unknown gates or malformed values: exit 1.
"""

import copy
from pathlib import Path
from typing import Any

from ...domain.sgv import REVIEW_GATES, SgvError, clone_violations, parse_sgv_profile
from .commands import register_document
from .store import OK, Report, Unusable, find_entry, guarded, loader, open_registry, today

DEFAULT_VERSION = "1.0.0"


def _changes(sets: list[str]) -> dict[str, dict[str, float]]:
    review: dict[str, dict[str, float]] = {}
    for item in sets:
        name, _, values = item.partition("=")
        if name not in REVIEW_GATES:
            raise Unusable(f"--set: gate revisável desconhecido: {name}")
        try:
            accept, reject = (float(v) for v in values.split(","))
        except ValueError as error:
            raise Unusable(f"--set {name}: use GATE=ACEITE,REJEIÇÃO") from error
        review[name] = {"accept": accept, "reject": reject}
    return review


def clone_document(
    parent_doc: dict[str, Any],
    parent: Any,
    new_id: str,
    version: str,
    review: dict[str, dict[str, float]],
    min_inliers: int | None,
    lineage: tuple[str, str, str],
) -> dict[str, Any]:
    """The parent's document, renamed, re-parented and changed only where asked."""
    document = copy.deepcopy(parent_doc)
    document["profile_id"], document["profile_version"] = new_id, version
    author, created, justification = lineage
    document["lineage"] = {
        "origin": "custom",
        "parent": {
            "profile_id": parent.profile_id,
            "profile_version": parent.profile_version,
            "sha256": parent.sha256,
        },
        "author": author,
        "created": created,
        "justification": justification,
    }
    for name, thresholds in review.items():
        document["review"][name] = thresholds
    if min_inliers is not None:
        document["hard_limits"]["min_inliers"] = min_inliers
    return document


def clone_file(
    custom: Path,
    official: Path,
    source: str,
    new_id: str,
    options: dict[str, Any],
) -> Report:
    """`options`: version, sets, min_inliers, by, reason and (tests) at."""

    def work() -> Report:
        opened = open_registry(custom, official)
        if opened.registry.kind != "custom":
            raise Unusable("clones vão para um registro custom")
        parent = find_entry(opened.parents or {}, source)
        if parent.state == "retired":
            raise SgvError(f"{source} está aposentado: não se clona um perfil aposentado")
        at = options.get("at") or today()
        document = clone_document(
            loader(official)(parent.path),
            parent.profile,
            new_id,
            options.get("version") or DEFAULT_VERSION,
            _changes(options.get("sets") or []),
            options.get("min_inliers"),
            (options["by"], at, options["reason"]),
        )
        child = parse_sgv_profile(document)
        if violations := clone_violations(child, parent.profile):
            raise SgvError("o clone afrouxaria o pai: " + "; ".join(violations))
        report = register_document(custom, opened, document, options["by"], options["reason"], at)
        return {**report, "parent": source, "changes": options.get("sets") or []}, OK

    return guarded(work)
